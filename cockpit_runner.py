"""Drive the installed Cockpit account-test form and read only our test records."""

from collections.abc import Callable
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import time
from threading import Event

from comtypes import COMError
import uiautomation as uia

from server import ProbeReply, generate_fingerprint_challenges, load_reference, score_model_fingerprint

INSTALL = Path(os.environ["LOCALAPPDATA"]) / "Cockpit Tools"
DATA = Path(os.environ.get("COCKPIT_TOOLS_DATA_DIR") or Path.home() / ".cockpit_tools") / "codex_pelican"
CLI = INSTALL / "cockpit-cli-bundled.exe"
APP = INSTALL / "cockpit-tools.exe"
SETUP = ("账号测智", "Account tests")
RESULT = ("测试结果", "Test results")
DISMISS = ("彻底关闭", "Close task")
CONFIRM_DISMISS = ("彻底关闭本次测试？", "Close this test?")
START = ("开始测试", "Start test")
PROMPT = ("提示词", "Prompt")
MODEL = ("模型", "AI model")
LIVE = ("running", "cancelling")
SAFE_ID = re.compile(r"[a-zA-Z0-9_-]+")


class CockpitError(Exception):
    """A short, safe message for the desktop panel."""


@dataclass(frozen=True)
class Account:
    id: str
    email: str
    plan: str

    @property
    def eligible(self) -> bool:
        return bool(self.email) and self.plan.lower() not in {"api_key", "api key", "web_session"}

    @property
    def label(self) -> str:
        local, _, domain = self.email.partition("@")
        suffix = local[-2:] if len(local) > 4 else ""
        masked = f"{local[:2]}…{suffix}"
        return f"{masked}@{domain}" if domain else masked


@dataclass(frozen=True)
class ResultRow:
    successful: int
    status: str
    candidate: str = ""
    confidence: float | None = None


def accounts() -> list[Account]:
    try:
        proc = subprocess.run(
            [str(CLI), "--json", "account", "list", "codex"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=12,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if proc.returncode != 0:
            raise ValueError
        rows = json.loads(proc.stdout)
        if not isinstance(rows, list):
            raise ValueError
        return [
            Account(str(row["id"]), str(row.get("email") or ""), str(row.get("plan") or ""))
            for row in rows
        ]
    except (OSError, KeyError, TypeError, ValueError, subprocess.TimeoutExpired) as error:
        raise CockpitError("无法读取 Cockpit 账号。请确认 Cockpit Tools 已运行。") from error


def _process_image_path(pid: int) -> str:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
    ]
    kernel.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return ""
    try:
        buffer = ctypes.create_unicode_buffer(32768)
        count = wintypes.DWORD(len(buffer))
        if kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(count)):
            return os.path.normcase(os.path.realpath(buffer.value))
        return ""
    finally:
        kernel.CloseHandle(handle)


def _window():
    image = os.path.normcase(os.path.realpath(APP))
    matches = [
        child for child in uia.GetRootControl().GetChildren()
        if child.ControlTypeName == "WindowControl"
        and child.ClassName == "Tauri Window"
        and child.Name == "Cockpit Tools"
        and not child.IsOffscreen
        and _process_image_path(child.ProcessId) == image
    ]
    if len(matches) > 1:
        raise CockpitError("发现多个 Cockpit 窗口，请保留一个主窗口。")
    return matches[0] if matches else None


def _wait(check: Callable, seconds: float, failure: str):
    end = time.monotonic() + seconds
    while True:
        try:
            result = check()
        except COMError:
            result = None
        if result is not None and result is not False:
            return result
        if time.monotonic() >= end:
            raise CockpitError(failure)
        time.sleep(0.25)


def _find(scope, kind: str, names: tuple[str, ...]):
    matches = [
        control for control, _ in uia.WalkControl(scope, maxDepth=35)
        if control.ControlTypeName == kind and control.Name in names and not control.IsOffscreen
    ]
    if len(matches) > 1:
        raise CockpitError("Cockpit 出现多个相同操作。为避免点错，本次检测已停下。")
    return matches[0] if matches else None


def _invoke(control):
    if control is None or not control.IsEnabled:
        raise CockpitError("Cockpit 的预期按钮当前不可用。")
    pattern = control.GetInvokePattern()
    if pattern is None:
        raise CockpitError("Cockpit 按钮未提供可访问的操作。")
    pattern.Invoke(0)


def _write(control, value: str):
    if control is None or not control.IsEnabled:
        raise CockpitError("Cockpit 的测试输入框当前不可用。")
    pattern = control.GetValuePattern()
    if pattern is None or pattern.IsReadOnly:
        raise CockpitError("Cockpit 的测试输入框不可编辑。")
    pattern.SetValue(value, 0)


def _read(control) -> str:
    return control.GetValuePattern().Value if control is not None else ""


def _choices(dialog):
    return [
        control for control, _ in uia.WalkControl(dialog, maxDepth=22)
        if control.ControlTypeName == "CheckBoxControl" and "@" in control.Name
    ]


def _plan_matches(label: str, plan: str) -> bool:
    words = set(re.findall(r"[a-zA-Z]+", label.lower().split(maxsplit=1)[-1]))
    aliases = {"plus": {"plus", "chatgptplusplan"}, "team": {"team", "business"}}
    return bool(words & aliases.get(plan.lower(), {plan.lower()}))


def _match_choices(choices, selected: list[Account]) -> set[int]:
    checked_positions = set()
    for account in selected:
        email = account.email.casefold()
        hits = [
            i for i, item in enumerate(choices)
            if item.Name.strip().split(maxsplit=1)[0].casefold() == email
        ]
        if len(hits) > 1:
            hits = [i for i in hits if _plan_matches(choices[i].Name, account.plan)]
        if len(hits) != 1 or hits[0] in checked_positions:
            raise CockpitError("无法唯一对应勾选的账号。请让 Cockpit 显示完整账号标识后重试。")
        checked_positions.add(hits[0])
    return checked_positions


def _checked(control) -> bool:
    pattern = control.GetTogglePattern()
    if pattern is None:
        raise CockpitError("无法读取 Cockpit 的账号勾选状态。")
    return pattern.ToggleState == uia.ToggleState.On


def _select(dialog, accounts_: list[Account]):
    choices = _choices(dialog)
    positions = _match_choices(choices, accounts_)
    for i, control in enumerate(choices):
        if _checked(control) != (i in positions):
            if not control.IsEnabled:
                raise CockpitError("Cockpit 测试账号当前不可更改。")
            control.GetTogglePattern().Toggle(0)
    _wait(
        lambda: all(_checked(c) == (i in positions) for i, c in enumerate(choices)),
        4,
        "Cockpit 未确认账号勾选状态。",
    )


def _rows(sql: str, args=()) -> list:
    database = DATA / "history.sqlite3"
    if not database.is_file():
        return []
    with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True, timeout=3) as connection:
        return connection.execute(sql, args).fetchall()


def _is_running() -> bool:
    return bool(_rows("SELECT 1 FROM batches WHERE status IN ('running','cancelling') LIMIT 1"))


def _get_batch(prompt: str, earliest: int):
    matches = []
    for batch_id, status, raw in _rows(
        "SELECT id,status,snapshot FROM batches WHERE created_at>=?", (earliest,)
    ):
        doc = json.loads(raw)
        if doc.get("prompt", "").strip() == prompt.strip():
            matches.append((batch_id, status, doc))
    if len(matches) > 1:
        raise CockpitError("发现重复执行的指纹题，本轮无法可靠归属。")
    return matches[0] if matches else None


def _verify_batch(batch, model: str, selected: list[Account]):
    if batch[2].get("model") != model:
        raise CockpitError("Cockpit 记录的请求模型与所选模型不同，已停止后续检测。")
    ids = [item["accountId"] for item in batch[2]["items"]]
    if len(ids) != len(selected) or set(ids) != {account.id for account in selected}:
        raise CockpitError("Cockpit 实际提交的账号与勾选名单不符，已停止后续检测。")
    return batch


def _artifact(batch_id: str, item_id: str, expected_count: int) -> ProbeReply:
    if not SAFE_ID.fullmatch(batch_id) or not SAFE_ID.fullmatch(item_id):
        raise CockpitError("Cockpit 的测试记录标识无效。")
    folder = (DATA / "artifacts").resolve()
    path = (folder / f"{batch_id}_{item_id}.json").resolve()
    if path.parent != folder or path.stat().st_size > 32 * 1024 * 1024:
        raise CockpitError("Cockpit 的测试原文文件无效。")
    raw = json.loads(path.read_text(encoding="utf-8")).get("rawReply")
    return ProbeReply(text=raw, expected_count=expected_count)


def _rejection(error: str) -> str:
    normalized = error.lower()
    if any(key in normalized for key in ("not supported", "model_not_found", "model is not", "不支持")):
        return "模型不支持"
    if any(key in normalized for key in ("429", "quota", "rate limit", "usage_limit", "额度", "限流")):
        return "额度或限流"
    if any(key in normalized for key in ("unauthorized", "401", "forbidden", "403", "授权")):
        return "授权或访问失败"
    if any(key in normalized for key in ("timed out", "timeout", "超时")):
        return "请求超时"
    return "请求失败"


class Desktop:
    def __init__(self):
        self.window = _window()
        if not self.window:
            if not APP.is_file():
                raise CockpitError("找不到 Cockpit Tools 安装程序。")
            subprocess.Popen([str(APP)], creationflags=subprocess.CREATE_NO_WINDOW)
            self.window = _wait(_window, 12, "无法打开 Cockpit Tools 主窗口。")

    def _dialog(self, names):
        return _find(self.window, "WindowControl", names)

    def setup(self):
        if _is_running():
            raise CockpitError("Cockpit 正在执行另一个测试。请等它完成后再检测。")
        visible = self._dialog(SETUP)
        if visible and _find(visible, "EditControl", PROMPT):
            return visible
        finished = self._dialog(RESULT)
        if finished:
            if _is_running():
                raise CockpitError("Cockpit 正在执行另一个测试。")
            _invoke(_find(finished, "ButtonControl", DISMISS))
            confirm = _wait(lambda: self._dialog(CONFIRM_DISMISS), 5, "Cockpit 未显示结果关闭确认。")
            if _is_running():
                raise CockpitError("Cockpit 正在执行另一个测试。")
            _invoke(_find(confirm, "ButtonControl", DISMISS))
            _wait(lambda: not self._dialog(RESULT), 5, "Cockpit 未关闭已完成的结果窗口。")
        opener = _find(self.window, "ButtonControl", SETUP)
        if opener is None:
            _invoke(_find(self.window, "ButtonControl", ("Codex",)))
            opener = _wait(
                lambda: _find(self.window, "ButtonControl", SETUP),
                8,
                "Cockpit 的 Codex 页没有显示账号测智入口。",
            )
        _invoke(opener)
        return _wait(
            lambda: self._dialog(SETUP),
            8,
            "Cockpit 没有打开测试表单。",
        )

    def prepare(self, selected: list[Account], model: str, prompt: str):
        form = self.setup()
        model_field = _wait(lambda: _find(form, "EditControl", MODEL), 6, "测试表单没有模型输入框。")
        prompt_field = _wait(lambda: _find(form, "EditControl", PROMPT), 6, "测试表单没有题目输入框。")
        _write(model_field, model)
        _write(prompt_field, prompt)
        _select(form, selected)
        if _read(model_field) != model or _read(prompt_field).strip() != prompt.strip():
            raise CockpitError("Cockpit 未保留所选模型或完整题目。")
        start = _find(form, "ButtonControl", START)
        if start is None or not start.IsEnabled or _is_running():
            raise CockpitError("Cockpit 尚未进入可提交状态。")
        return start

    def sample(self, selected: list[Account], model: str, prompt: str):
        start = self.prepare(selected, model, prompt)
        earliest = int(time.time() * 1000) - 1000
        _invoke(start)
        first = _wait(lambda: _get_batch(prompt, earliest), 25, "未读到 Cockpit 执行记录。请在 Cockpit 查看当前测试。")
        _verify_batch(first, model, selected)

        def finished():
            batch = _get_batch(prompt, earliest)
            if batch and batch[1] not in LIVE:
                return _verify_batch(batch, model, selected)
            return None

        return _wait(finished, 940, "等待 Cockpit 测试超时。未自动重发请求。")


def run_detection(
    selected: list[Account],
    model: str,
    stop: Event,
    progress: Callable[[str, dict[str, ResultRow]], None],
):
    load_reference()
    samples: dict[str, list[ProbeReply]] = {account.id: [] for account in selected}
    rejected: dict[str, str] = {}
    last_error: dict[str, str] = {}
    outcomes = {}
    interruption = ""
    challenges = generate_fingerprint_challenges(3)["challenges"]
    with uia.UIAutomationInitializerInThread():
        if stop.is_set():
            return
        cockpit = Desktop()
        for number, challenge in enumerate(challenges, 1):
            pending = [account for account in selected if account.id not in rejected]
            if not pending or stop.is_set():
                break
            for account in pending:
                outcomes[account.id] = ResultRow(len(samples[account.id]), f"第 {number}/3 题")
            progress(f"第 {number}/3 题 · {len(pending)} 个账号", outcomes.copy())
            try:
                batch_id, _, batch = cockpit.sample(pending, model, challenge["prompt"])
            except (CockpitError, COMError) as error:
                interruption = str(error) if isinstance(error, CockpitError) else "暂时无法访问 Cockpit 窗口。"
                break
            for item in batch["items"]:
                aid = item["accountId"]
                if item["status"] == "completed":
                    try:
                        samples[aid].append(_artifact(batch_id, item["id"], challenge["expected_count"]))
                    except (OSError, KeyError, ValueError, CockpitError):
                        last_error[aid] = "无法读取有效原文"
                else:
                    label = _rejection(item.get("error") or "")
                    last_error[aid] = label
                    if label in {"模型不支持", "授权或访问失败"}:
                        rejected[aid] = label

    for account in selected:
        replies = samples[account.id]
        if not replies:
            outcomes[account.id] = ResultRow(0, last_error.get(account.id, "检测中止" if interruption else "未检测"))
            continue
        try:
            score = score_model_fingerprint(replies)
        except Exception:
            outcomes[account.id] = ResultRow(0, "样本无法评分")
            continue
        used = score["used_replies"]
        label = {"scored": "已评分", "partial": "仅候选排名", "not_model": "序列形态异常"}.get(
            score["status"], "样本不足"
        )
        outcomes[account.id] = ResultRow(used, label, score["candidate_name"] or "", score["probability"])
    if interruption:
        message = f"检测中止。{interruption}"
    else:
        message = "已停止后续题目并整理结果" if stop.is_set() else "检测完成"
    progress(message, outcomes)

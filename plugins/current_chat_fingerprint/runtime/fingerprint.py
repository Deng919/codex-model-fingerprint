"""Offline fingerprint scoring and bounded current-conversation sampling."""

import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import Annotated, Any
from uuid import uuid4

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from .vendor import lmfpd
from .vendor.lmfpd import LmfpdError

REFERENCE = Path(__file__).resolve().parent / "reference"
DETECTOR_SHA256 = "fcb574e118f6ed1a5d60594284125d9fa9c69ff1dc286b7b94fd7bf162646fd2"


class ProbeReply(BaseModel):
    text: Annotated[str, Field(min_length=1, max_length=16_384, description="目标模型最终回答的原文")]
    expected_count: Annotated[int, Field(ge=1, le=1000, strict=True, description="对应挑战要求的数字个数")]


@lru_cache(maxsize=1)
def load_reference():
    with (REFERENCE / "shared_detector.bin").open("rb") as detector_file:
        actual_hash = hashlib.file_digest(detector_file, "sha256").hexdigest()
    if actual_hash != DETECTOR_SHA256:
        raise ToolError("指纹库 SHA-256 与固定的参考库快照不符。")
    return lmfpd.load(str(REFERENCE))


def generate_fingerprint_challenges(
    count: Annotated[int, Field(ge=1, le=3, strict=True, description="挑战数量，默认 3")] = 3,
) -> dict[str, Any]:
    """生成 1–3 道 lm-detector 原始数字挑战。逐题向同一目标模型发问，保留对应的 expected_count。"""
    return {"challenges": lmfpd.generate_challenges(count)}


@dataclass(frozen=True)
class Reference:
    detector: lmfpd.Detector
    sha256: str
    update: str = "fixed"
    note: str = ""

    def metadata(self) -> dict[str, Any]:
        return {
            "reference_built_at": self.detector.built_at,
            "reference_sha256": self.sha256,
            "reference_update": self.update,
            "reference_note": self.note,
        }


def bundled_reference() -> Reference:
    return Reference(load_reference(), DETECTOR_SHA256)


def score_model_fingerprint(
    replies: Annotated[list[ProbeReply], Field(min_length=1, max_length=3)],
) -> dict[str, Any]:
    """对 1–3 条原始回复进行本地模型指纹评分。仅在三个有效样本时提供参考库内置信度。"""
    return _score(replies, bundled_reference())


def _score(replies: list[ProbeReply], reference: Reference) -> dict[str, Any]:
    normalized = {reply.text.strip() for reply in replies}
    if "" in normalized or len(normalized) != len(replies):
        raise ToolError("请提交非空、彼此独立的模型回答。")

    result = reference.detector.analyze(
        [{"text": reply.text, "expected_count": reply.expected_count} for reply in replies]
    )
    return {
        "status": result["decision"],
        "candidate": result["prediction"] or None,
        "candidate_name": result["prediction_name"] or None,
        "probability": result["probability"],
        "probability_status": result["probability_status"],
        "top_candidates": result["results"][:5],
        "used_replies": result["used_outputs"],
        "diagnostics": result["diagnostics"],
        **reference.metadata(),
        "interpretation": "候选排序只覆盖参考库。置信度表示库内匹配，无法独立认证模型身份。",
    }


CURRENT_CHAT_ROUNDS = 3
CURRENT_CHAT_TTL = 600
MAX_CURRENT_CHAT_RUNS = 12
CURRENT_CHAT_SAMPLE_INSTRUCTIONS = (
    "在同一个当前对话中，由正在回答的助手直接生成本题的数字串。"
    "逐位选择，不参照前几题的数字，也不把题目交给代码、其他工具、其他模型或子代理。"
    "直接用本工具提交本题的 reply；不要先向用户发送数字串。"
    "工具返回下一题时继续，直到返回 completed，再向用户汇报候选模型和有效样本数。"
)


@dataclass
class CurrentChatRun:
    challenges: list[lmfpd.Challenge]
    expires_at: float
    reference: Reference
    session: dict[str, str | None] | None = None
    replies: list[ProbeReply] = field(default_factory=list)
    result: dict[str, Any] | None = None


def _current_chat_step(run_id: str, run: CurrentChatRun) -> dict[str, Any]:
    if run.result is not None:
        return run.result
    index = len(run.replies)
    challenge = run.challenges[index]
    return {
        "status": "awaiting_sample",
        "scope": "same_conversation",
        "round": index + 1,
        "total_rounds": len(run.challenges),
        "run_id": run_id,
        "probe_id": challenge["id"],
        "prompt": challenge["prompt"],
        "expected_count": challenge["expected_count"],
        "instructions": CURRENT_CHAT_SAMPLE_INSTRUCTIONS,
        "next_tool": "detect_current_chat_model",
        **run.reference.metadata(),
    }


class CurrentChatDetector:
    """Keep one immutable reference selection per in-memory probe run."""

    def __init__(
        self,
        select_reference: Callable[[], Reference] = bundled_reference,
        session_details: Callable[[str | None], dict[str, str | None]] | None = None,
    ):
        self._select_reference = select_reference
        self._session_details = session_details
        self._runs: dict[str, CurrentChatRun] = {}
        self._lock = Lock()

    def detect_current_chat_model(
        self,
        run_id: Annotated[str | None, Field(max_length=40, description="工具返回的 run_id，首次省略")] = None,
        probe_id: Annotated[str | None, Field(max_length=80, description="工具返回的本题 probe_id，首次省略")] = None,
        reply: Annotated[str | None, Field(max_length=16_384, description="直接在当前对话生成的数字序列，首次省略")] = None,
        thread_id: Annotated[str | None, Field(max_length=36, description="可选，当前 Codex 执行环境的 CODEX_THREAD_ID；仅首次提交")] = None,
    ) -> dict[str, Any]:
        """测当前正在回答这条对话的模型。首次空参调用。每次收到题目后，由本对话的助手亲自选数，把数字串与返回的 run_id、probe_id 交回同一工具，自动完成三题。"""
        start = run_id is None and probe_id is None and reply is None
        if thread_id and not start:
            raise ToolError('thread_id 仅在启动检测时接收。')
        reference = self._select_reference() if start else None
        session = self._session_details(thread_id) if start and self._session_details else None
        with self._lock:
            now = time.monotonic()
            for expired in [key for key, run in self._runs.items() if run.expires_at <= now]:
                del self._runs[expired]

            if reference is not None:
                if len(self._runs) >= MAX_CURRENT_CHAT_RUNS:
                    completed = next((key for key, run in self._runs.items() if run.result is not None), None)
                    if completed is None:
                        raise ToolError("当前有多组尚未完成的对话检测，请结束已有检测后重试。")
                    del self._runs[completed]
                run_id = uuid4().hex
                run = CurrentChatRun(lmfpd.generate_challenges(CURRENT_CHAT_ROUNDS), now + CURRENT_CHAT_TTL, reference, session)
                self._runs[run_id] = run
                return _current_chat_step(run_id, run)

            if not run_id or not probe_id or reply is None or not reply.strip():
                raise ToolError("请一起提交本轮的 run_id、probe_id 和在当前对话生成的数字串。")

            run = self._runs.get(run_id)
            if run is None:
                raise ToolError("这次检测已过期或工具进程已重连。请在这条对话里重新开始。")

            text = reply.strip()
            index = len(run.replies)
            issued = run.challenges[:index]
            for previous, saved in zip(issued, run.replies, strict=True):
                if previous["id"] == probe_id:
                    if saved.text == text:
                        return _current_chat_step(run_id, run)
                    raise ToolError("这道题已经提交。请继续工具返回的当前题目。")
            if index >= len(run.challenges) or run.challenges[index]["id"] != probe_id:
                raise ToolError("probe_id 与这次检测的当前题目不符。")
            if any(saved.text == text for saved in run.replies):
                raise ToolError("这段数字串已用于上一题。请在当前对话为本题直接生成一份新样本。")

            sample = ProbeReply(text=text, expected_count=run.challenges[index]["expected_count"])
            if index + 1 == len(run.challenges):
                score = _score([*run.replies, sample], run.reference)
                run.result = {
                    "status": "completed",
                    "scope": "same_conversation",
                    "candidate": score["candidate"],
                    "candidate_name": score["candidate_name"] if score["candidate"] else None,
                    "ranking_status": score["status"],
                    "used_replies": score["used_replies"],
                    "submitted_replies": len(run.challenges),
                    "diagnostics": score["diagnostics"],
                    "top_candidates": [
                        {"model": row["model"], "display_name": row["display_name"]}
                        for row in score["top_candidates"]
                    ],
                    **run.reference.metadata(),
                    **({"session": run.session} if run.session is not None else {}),
                    "interpretation": "候选依据当前对话里的数字样本。样本共享对话上下文，因此只报告匹配排名。",
                }
            run.replies.append(sample)
            run.expires_at = now + CURRENT_CHAT_TTL
            return _current_chat_step(run_id, run)


detect_current_chat_model = CurrentChatDetector().detect_current_chat_model

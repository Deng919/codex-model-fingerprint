"""Native Windows front end for Cockpit model fingerprint checks."""

import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import queue
from threading import Event, Thread
import tkinter as tk
from tkinter import messagebox, ttk

from cockpit_runner import Account, CockpitError, ResultRow, accounts, run_detection

DEFAULT_MODEL = "gpt-6.3-astra"
BANK = Path(__file__).resolve().parent / "reference" / "unified_bank.json"


class Panel:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Cockpit 模型指纹检测")
        self.root.geometry("940x540")
        self.root.minsize(760, 420)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.inbox: queue.Queue = queue.Queue()
        self.selected: set[str] = set()
        self.account_list: list[Account] = []
        self.running = False
        self.loading = False
        self.stop = Event()
        self.model = tk.StringVar(value=DEFAULT_MODEL)
        self.status = tk.StringVar(value="正在读取 Cockpit 账号…")
        self.selection_text = tk.StringVar(value="")

        shell = ttk.Frame(root, padding=(22, 18))
        shell.pack(fill="both", expand=True)
        ttk.Label(shell, text="模型指纹检测", font=("Microsoft YaHei UI", 18, "bold")).pack(anchor="w")
        actions = ttk.Frame(shell, padding=(0, 16, 0, 12))
        actions.pack(fill="x")
        ttk.Label(actions, text="请求模型").pack(side="left")
        bank = json.loads(BANK.read_text(encoding="utf-8"))
        model_names = [row["id"] for row in bank["models"] if row["family"] == "gpt"]
        choices = [DEFAULT_MODEL, *sorted(model for model in model_names if model != DEFAULT_MODEL)]
        self.model_input = ttk.Combobox(actions, textvariable=self.model, values=choices, width=29)
        self.model_input.pack(side="left", padx=(8, 16))
        self.start = ttk.Button(actions, text="检测", command=self.detect)
        self.start.pack(side="left")
        self.stop_button = ttk.Button(actions, text="停止后续题目", command=self.request_stop, state="disabled")
        self.stop_button.pack(side="left", padx=8)
        self.refresh_button = ttk.Button(actions, text="刷新账号", command=self.refresh)
        self.refresh_button.pack(side="right")

        summary = ttk.Frame(shell)
        summary.pack(fill="x", pady=(0, 7))
        self.select_all = ttk.Button(summary, text="全选可测账号", command=self.toggle_all)
        self.select_all.pack(side="left")
        ttk.Label(summary, textvariable=self.selection_text).pack(side="left", padx=12)

        pane = ttk.Frame(shell)
        pane.pack(fill="both", expand=True)
        columns = ("selected", "account", "plan", "status", "candidate", "samples", "confidence")
        self.table = ttk.Treeview(pane, columns=columns, show="headings", selectmode="browse")
        headings = (
            ("selected", "选择", 54, "center"), ("account", "Cockpit 账号", 174, "w"),
            ("plan", "套餐", 72, "w"), ("status", "状态", 140, "w"),
            ("candidate", "最匹配的模型", 185, "w"), ("samples", "有效样本", 75, "center"),
            ("confidence", "库内置信度", 96, "e"),
        )
        for key, label, width, anchor in headings:
            self.table.heading(key, text=label, anchor=anchor)
            self.table.column(key, width=width, minwidth=40, anchor=anchor, stretch=key in {"account", "candidate"})
        self.table.tag_configure("unavailable", foreground="#737373")
        self.table.pack(side="left", fill="both", expand=True)
        scrollbar = ttk.Scrollbar(pane, orient="vertical", command=self.table.yview)
        scrollbar.pack(side="right", fill="y")
        self.table.configure(yscrollcommand=scrollbar.set)
        self.table.bind("<ButtonRelease-1>", self.click_row)
        self.table.bind("<space>", self.key_toggle)

        ttk.Label(shell, text="每个账号最多发送 3 道指纹题。检测会使用所选账号的额度。").pack(anchor="w", pady=(10, 2))
        ttk.Label(shell, textvariable=self.status, wraplength=830).pack(anchor="w", pady=(2, 0))

        self.refresh()
        self.root.after(80, self.drain)

    def refresh(self):
        if self.running or self.loading:
            return
        self.loading = True
        self.set_buttons()
        self.status.set("正在读取 Cockpit 账号…")

        def read():
            try:
                self.inbox.put(("accounts", accounts()))
            except CockpitError as error:
                self.inbox.put(("error", str(error)))
            except Exception:
                self.inbox.put(("error", "读取账号时发生异常。"))

        Thread(target=read, daemon=True).start()

    def populate(self, rows: list[Account]):
        known = {row.id for row in rows if row.eligible}
        self.selected.intersection_update(known)
        self.account_list = rows
        self.table.delete(*self.table.get_children())
        for row in rows:
            self.table.insert(
                "", "end", iid=row.id,
                values=(
                    "☑" if row.id in self.selected else "☐" if row.eligible else "—",
                    row.label,
                    row.plan,
                    "待检测" if row.eligible else "此入口不支持",
                    "—", "—", "—",
                ),
                tags=() if row.eligible else ("unavailable",),
            )
        self.status.set("选择模型和账号，然后点「检测」。")
        self.update_selection()

    def click_row(self, event):
        if self.table.identify_column(event.x) == "#1":
            self.toggle(self.table.identify_row(event.y))

    def key_toggle(self, _event):
        self.toggle(self.table.focus())
        return "break"

    def toggle(self, account_id: str):
        if self.running:
            return
        if not any(row.id == account_id and row.eligible for row in self.account_list):
            return
        if account_id in self.selected:
            self.selected.remove(account_id)
        else:
            self.selected.add(account_id)
        self.update_selection()

    def toggle_all(self):
        if self.running:
            return
        eligible = {row.id for row in self.account_list if row.eligible}
        self.selected = set() if self.selected == eligible else eligible
        self.update_selection()

    def update_selection(self):
        eligible = sum(row.eligible for row in self.account_list)
        for row in self.account_list:
            mark = "☑" if row.id in self.selected else "☐" if row.eligible else "—"
            self.table.set(row.id, "selected", mark)
        self.selection_text.set(f"已选 {len(self.selected)} / {eligible}")
        self.select_all.configure(text="取消全选" if eligible and len(self.selected) == eligible else "全选可测账号")
        self.set_buttons()

    def set_buttons(self):
        can_edit = not self.running and not self.loading
        self.start.configure(state="normal" if can_edit and self.selected else "disabled")
        self.model_input.configure(state="normal" if can_edit else "disabled")
        self.select_all.configure(state="normal" if can_edit and self.account_list else "disabled")
        self.refresh_button.configure(state="normal" if can_edit else "disabled")
        self.stop_button.configure(state="normal" if self.running else "disabled")

    def detect(self):
        if self.running or self.loading or not self.selected:
            return
        model = self.model.get().strip()
        if not model or len(model) > 128 or any(char.isspace() for char in model):
            self.status.set("请选择或输入有效的模型名称。")
            return
        selected = [row for row in self.account_list if row.id in self.selected]
        for row in self.account_list:
            initial = "排队中" if row.id in self.selected else "待检测" if row.eligible else "此入口不支持"
            self.paint(row.id, ResultRow(0, initial))
        self.running = True
        self.stop.clear()
        self.set_buttons()
        self.status.set(f"正在准备检测 · {model}")

        def test():
            try:
                run_detection(selected, model, self.stop, lambda info, rows: self.inbox.put(("progress", (info, rows))))
            except CockpitError as error:
                self.inbox.put(("error", str(error)))
            except Exception:
                self.inbox.put(("error", "检测流程异常中止。请查看 Cockpit 的测试记录。"))
            finally:
                self.inbox.put(("done", None))

        Thread(target=test, daemon=True).start()

    def paint(self, account_id: str, result: ResultRow):
        if not self.table.exists(account_id):
            return
        self.table.set(account_id, "status", result.status)
        self.table.set(account_id, "candidate", result.candidate or "—")
        self.table.set(account_id, "samples", result.successful if result.successful else "—")
        confidence = f"{100 * result.confidence:.2f}%" if result.confidence is not None else "—"
        self.table.set(account_id, "confidence", confidence)

    def drain(self):
        while True:
            try:
                operation, data = self.inbox.get_nowait()
            except queue.Empty:
                break
            if operation == "accounts":
                self.loading = False
                self.populate(data)
            elif operation == "error":
                if self.loading:
                    self.loading = False
                    self.set_buttons()
                if self.running:
                    for account_id in self.selected:
                        shown = str(self.table.set(account_id, "status"))
                        if shown == "排队中" or shown.endswith(" 题"):
                            self.table.set(account_id, "status", "批次已中止")
                self.status.set(data)
            elif operation == "progress":
                status, results = data
                self.status.set(status)
                for account_id, result in results.items():
                    self.paint(account_id, result)
            elif operation == "done":
                self.running = False
                self.set_buttons()
        self.root.after(80, self.drain)

    def request_stop(self):
        self.stop.set()
        self.stop_button.configure(state="disabled")
        self.status.set("已请求停止后续题目，正在等待当前题目结束。")

    def close(self):
        self.stop.set()
        if self.running:
            self.status.set("已请求停止后续题目。当前发送的题目结束后可关闭。")
            return
        self.root.destroy()


def main():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    lock = kernel.CreateMutexW(None, False, r"Local\CockpitModelFingerprintPanel")
    already_open = ctypes.get_last_error() == 183
    if not lock:
        raise OSError("Cannot reserve the fingerprint panel instance.")
    try:
        root = tk.Tk()
        if already_open:
            root.withdraw()
            messagebox.showinfo("模型指纹检测", "检测面板已经打开。", parent=root)
            root.destroy()
            return
        style = ttk.Style(root)
        style.theme_use("vista")
        Panel(root)
        root.mainloop()
    finally:
        kernel.CloseHandle(lock)


if __name__ == "__main__":
    main()

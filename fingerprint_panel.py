"""Native Windows front end for Cockpit model fingerprint checks."""

import ctypes
from ctypes import wintypes
from dataclasses import replace
import json
from pathlib import Path
import queue
from threading import Event, Thread
import tkinter as tk
from tkinter import messagebox, ttk

from cockpit_runner import Account, CockpitError, ResultRow, accounts, run_detection

DEFAULT_MODEL = "gpt-6.3-astra"
BANK = Path(__file__).resolve().parent / "reference" / "unified_bank.json"
PAGE = "#f1f5f7"
SURFACE = "#ffffff"
TEXT = "#182b35"
MUTED = "#516674"
BORDER = "#d6e1e6"
ACCENT = "#11685d"
FONT = "Microsoft YaHei UI"


def configure_styles(root: tk.Tk):
    root.configure(background=PAGE)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", font=(FONT, 10), foreground=TEXT, background=PAGE)
    style.configure("Surface.TFrame", background=SURFACE)
    style.configure("Surface.TLabel", foreground=TEXT, background=SURFACE)
    style.configure("Muted.TLabel", foreground=MUTED)
    style.configure("Note.TLabel", foreground=MUTED, background=SURFACE)
    style.configure("Title.TLabel", font=(FONT, 22, "bold"))
    style.configure("Section.TLabel", font=(FONT, 11, "bold"), background=SURFACE)
    style.configure("Detail.TLabel", font=(FONT, 10, "bold"), background=SURFACE)
    style.configure("TButton", padding=(13, 7), bordercolor=BORDER)
    style.configure("Action.TButton", background=ACCENT, foreground="#ffffff", font=(FONT, 10, "bold"), bordercolor=ACCENT)
    style.map(
        "Action.TButton",
        background=[("disabled", "#dfebe9"), ("active", "#0c574e")],
        foreground=[("disabled", "#536b68")],
    )
    style.configure("Result.Treeview", background=SURFACE, fieldbackground=SURFACE, foreground=TEXT, rowheight=35, borderwidth=0)
    style.configure("Result.Treeview.Heading", background="#edf3f5", foreground=TEXT, font=(FONT, 10, "bold"), padding=(8, 8))
    style.map("Result.Treeview", background=[("selected", "#d9ebe7")], foreground=[("selected", TEXT)])


def confidence_text(result: ResultRow) -> str:
    if result.confidence is not None:
        return f"{100 * result.confidence:.2f}%"
    if result.candidate:
        return "仅排名" if result.successful < 3 else "未校准"
    if result.status.startswith("正在检测") or result.status in {"排队中", "等待样本"}:
        return "采样中"
    return "未评分"


class Panel:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Cockpit 模型指纹检测")
        self.root.geometry("1040x650")
        self.root.minsize(810, 500)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        configure_styles(root)
        self.inbox: queue.Queue = queue.Queue()
        self.selected: set[str] = set()
        self.account_list: list[Account] = []
        self.results: dict[str, ResultRow] = {}
        self.running = False
        self.loading = False
        self.stop = Event()
        self.model = tk.StringVar(value=DEFAULT_MODEL)
        self.status = tk.StringVar(value="正在读取 Cockpit 账号…")
        self.selection_text = tk.StringVar(value="")
        self.heading = tk.StringVar(value="账号检测")
        self.detail_title = tk.StringVar(value="结果说明")
        self.detail = tk.StringVar(value="3 个有效样本才显示置信度。样本不足时仍可显示候选排名。")

        shell = ttk.Frame(root, padding=(24, 18))
        shell.pack(fill="both", expand=True)
        ttk.Label(shell, text="模型指纹检测", style="Title.TLabel").pack(anchor="w", pady=(0, 15))

        controls = ttk.Frame(shell, style="Surface.TFrame", padding=(14, 10))
        controls.pack(fill="x", pady=(0, 12))
        ttk.Label(controls, text="请求模型", style="Surface.TLabel").pack(side="left")
        bank = json.loads(BANK.read_text(encoding="utf-8"))
        model_names = [row["id"] for row in bank["models"] if row["family"] == "gpt"]
        choices = [DEFAULT_MODEL, *sorted(model for model in model_names if model != DEFAULT_MODEL)]
        self.model_input = ttk.Combobox(controls, textvariable=self.model, values=choices, width=23)
        self.model_input.pack(side="left", padx=(8, 14))
        self.start = ttk.Button(controls, text="开始检测", style="Action.TButton", command=self.detect)
        self.start.pack(side="left")
        self.stop_button = ttk.Button(controls, text="停止后续题目", command=self.request_stop, state="disabled")
        self.stop_button.pack(side="left", padx=8)
        self.refresh_button = ttk.Button(controls, text="刷新账号", command=self.refresh)
        self.refresh_button.pack(side="right")

        results = ttk.Frame(shell, style="Surface.TFrame", padding=(12, 8, 12, 8))
        results.pack(fill="both", expand=True)
        bar = ttk.Frame(results, style="Surface.TFrame")
        bar.pack(fill="x", pady=(0, 8))
        ttk.Label(bar, textvariable=self.heading, style="Section.TLabel").pack(side="left")
        self.select_all = ttk.Button(bar, text="全选可测", command=self.toggle_all)
        self.select_all.pack(side="right")
        ttk.Label(bar, textvariable=self.selection_text, style="Note.TLabel").pack(side="right", padx=10)

        table_box = ttk.Frame(results, style="Surface.TFrame")
        table_box.pack(fill="both", expand=True)
        table_box.grid_columnconfigure(0, weight=1)
        table_box.grid_rowconfigure(0, weight=1)
        columns = ("selected", "account", "plan", "candidate", "confidence", "samples", "status")
        self.table = ttk.Treeview(table_box, columns=columns, show="headings", selectmode="browse", style="Result.Treeview")
        headings = (
            ("selected", "选择", 54, "center"), ("account", "账号", 172, "w"),
            ("plan", "套餐", 78, "w"), ("candidate", "最匹配的模型", 185, "w"),
            ("confidence", "库内置信度", 116, "center"), ("samples", "样本", 66, "center"),
            ("status", "状态", 140, "w"),
        )
        for key, label, width, anchor in headings:
            self.table.heading(key, text=label, anchor=anchor)
            self.table.column(key, width=width, minwidth=width, anchor=anchor, stretch=key in {"account", "candidate"})
        for tag, color in {
            "unavailable": "#6b7780", "scored": "#0d6457", "partial": "#80500c", "error": "#9b3333"
        }.items():
            self.table.tag_configure(tag, foreground=color)
        self.table.grid(row=0, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(table_box, orient="vertical", command=self.table.yview)
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal = ttk.Scrollbar(table_box, orient="horizontal", command=self.table.xview)
        horizontal.grid(row=1, column=0, sticky="ew")
        self.table.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.table.bind("<ButtonRelease-1>", self.click_row)
        self.table.bind("<space>", self.key_toggle)
        self.table.bind("<<TreeviewSelect>>", self.update_detail)

        notes = ttk.Frame(results, style="Surface.TFrame", padding=(4, 8, 4, 2))
        notes.pack(fill="x")
        ttk.Label(notes, textvariable=self.detail_title, style="Detail.TLabel").pack(anchor="w")
        description = ttk.Label(notes, textvariable=self.detail, style="Note.TLabel", justify="left")
        description.pack(fill="x", anchor="w", pady=(3, 0))
        notes.bind("<Configure>", lambda event: description.configure(wraplength=max(450, event.width - 8)))

        footer = ttk.Frame(shell)
        footer.pack(fill="x", pady=(10, 0))
        left_status = ttk.Label(footer, textvariable=self.status, justify="left")
        left_status.pack(side="left", fill="x", expand=True)
        footer.bind("<Configure>", lambda event: left_status.configure(wraplength=max(410, event.width - 300)))
        ttk.Label(footer, text="每个账号最多 3 道题 · 使用账号额度", style="Muted.TLabel").pack(side="right", padx=(10, 0))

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
            initial = ("待检测", "") if row.eligible else ("此入口不支持", "Cockpit 的账号测智入口不支持此账号类型。")
            result = self.results.get(row.id, ResultRow(0, initial[0], detail=initial[1]))
            self.table.insert(
                "", "end", iid=row.id,
                values=("☐" if row.eligible else "—", row.label, row.plan, "", "", "", ""),
                tags=() if row.eligible else ("unavailable",),
            )
            self.paint(row.id, result)
        self.status.set("选择模型和账号，然后点「开始检测」。")
        self.update_selection()
        self.update_detail()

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
        self.select_all.configure(text="取消全选" if eligible and len(self.selected) == eligible else "全选可测")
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
        self.heading.set(f"检测结果 · {model}")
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
        self.results[account_id] = result
        self.table.set(account_id, "status", result.status)
        self.table.set(account_id, "candidate", result.candidate or "—")
        self.table.set(account_id, "samples", f"{result.successful}/3")
        self.table.set(account_id, "confidence", confidence_text(result))
        if result.confidence is not None:
            tag = "scored"
        elif result.candidate:
            tag = "partial"
        elif result.status == "此入口不支持":
            tag = "unavailable"
        elif result.detail and result.status not in {"等待样本", "未检测"} and not result.status.startswith("正在检测"):
            tag = "error"
        else:
            tag = ""
        self.table.item(account_id, tags=(tag,) if tag else ())
        if account_id in self.table.selection():
            self.update_detail()

    def update_detail(self, _event=None):
        selection = self.table.selection()
        if selection:
            account_id = selection[0]
            result = self.results.get(account_id)
            self.detail_title.set(f"{self.table.set(account_id, 'account')} · {self.table.set(account_id, 'status')}")
            self.detail.set(
                result.detail if result and result.detail
                else "3 个有效样本才显示置信度。待检测或请求失败的账号没有可用分数。"
            )
            return
        self.detail_title.set("结果说明")
        self.detail.set("3 个有效样本才显示置信度。点选账号可查看这一行为什么有分或缺分。")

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
                        if shown == "排队中" or shown.startswith("正在检测"):
                            previous = self.results[account_id]
                            self.paint(account_id, replace(previous, status="批次已中止", detail=data))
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
        Panel(root)
        root.mainloop()
    finally:
        kernel.CloseHandle(lock)


if __name__ == "__main__":
    main()

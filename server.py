"""Cockpit-compatible MCP entry point using the shared offline scorer."""

import subprocess
import sys
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from plugins.current_chat_fingerprint.runtime.fingerprint import (
    LmfpdError,
    ProbeReply,
    REFERENCE,
    detect_current_chat_model,
    generate_fingerprint_challenges,
    load_reference,
    score_model_fingerprint,
)

server = MCPServer(
    "cockpit-model-fingerprint",
    title="模型指纹检测",
    version="0.3.0",
    instructions=(
        "本地运行 lm-detector。检测当前对话所用模型时，直接调用 detect_current_chat_model，"
        "由当前助手在同一对话内完成三轮采样。检测其他目标的独立回答时，使用生成题目与离线评分工具。"
    ),
)
read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)

server.add_tool(generate_fingerprint_challenges, title="生成指纹测试题", annotations=read_only, structured_output=True)
server.add_tool(score_model_fingerprint, title="分析模型指纹", annotations=read_only, structured_output=True)
server.add_tool(detect_current_chat_model, title="检测当前对话的模型指纹", annotations=read_only, structured_output=True)


@server.tool(title="打开一键指纹检测")
def open_fingerprint_panel() -> dict[str, str]:
    """打开本地面板，在其中选择模型和 Cockpit 账号并启动检测。"""
    if sys.platform != "win32":
        raise ToolError("此面板需要 Windows 上的 Cockpit Tools。")
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    panel = Path(__file__).with_name("fingerprint_panel.py")
    if not pythonw.is_file():
        raise ToolError("找不到项目的 Windows 图形运行环境。")
    subprocess.Popen(
        [str(pythonw), str(panel)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
        cwd=str(panel.parent),
    )
    return {"status": "launched", "title": "Cockpit 模型指纹检测"}

if __name__ == "__main__":
    server.run(transport="stdio")

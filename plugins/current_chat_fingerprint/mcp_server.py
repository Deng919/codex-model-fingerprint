"""Standalone MCP entry point for the current-conversation detector."""

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from runtime.fingerprint import CurrentChatDetector
from runtime.live_reference import select_reference
from runtime.session_details import session_details

server = MCPServer(
    "current-chat-fingerprint",
    title="当前会话模型指纹",
    version="0.3.0",
    instructions=(
        "在当前会话里检测时，调用 detect_current_chat_model；可在首次传入本会话的 CODEX_THREAD_ID。"
        "从同一会话依次提交三道题的数字串，再汇报会话来源、模型候选和有效样本数。"
    ),
)
server.add_tool(
    CurrentChatDetector(select_reference, session_details).detect_current_chat_model,
    title="检测当前会话模型指纹",
    annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False),
    structured_output=True,
)

if __name__ == "__main__":
    server.run(transport="stdio")

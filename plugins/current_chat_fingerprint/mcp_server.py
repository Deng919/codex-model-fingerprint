"""Standalone MCP entry point for the current-conversation detector."""

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from runtime.fingerprint import CurrentChatDetector
from runtime.live_reference import select_reference

server = MCPServer(
    "current-chat-fingerprint",
    title="当前会话模型指纹",
    version="0.2.0",
    instructions=(
        "在当前会话里检测时，空参调用 detect_current_chat_model；"
        "从同一会话依次提交三道题的数字串，再汇报模型候选和有效样本数。"
    ),
)
server.add_tool(
    CurrentChatDetector(select_reference).detect_current_chat_model,
    title="检测当前会话模型指纹",
    annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False),
    structured_output=True,
)

if __name__ == "__main__":
    server.run(transport="stdio")

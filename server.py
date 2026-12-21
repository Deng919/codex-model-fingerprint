"""Offline model-fingerprint tools served over MCP stdio."""

import hashlib
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from vendor import lmfpd

REFERENCE = Path(__file__).resolve().parent / "reference"
DETECTOR_SHA256 = "fcb574e118f6ed1a5d60594284125d9fa9c69ff1dc286b7b94fd7bf162646fd2"

server = MCPServer(
    "cockpit-model-fingerprint",
    title="模型指纹检测",
    version="0.2.1",
    instructions="本地运行 lm-detector。先生成挑战，再将目标模型的独立回答与对应 expected_count 交给评分工具。",
)
read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)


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


@server.tool(title="生成指纹测试题", annotations=read_only, structured_output=True)
def generate_fingerprint_challenges(
    count: Annotated[int, Field(ge=1, le=3, strict=True, description="挑战数量，默认 3")] = 3,
) -> dict[str, Any]:
    """生成 1–3 道 lm-detector 原始数字挑战。逐题向同一目标模型发问，保留对应的 expected_count。"""
    return {"challenges": lmfpd.generate_challenges(count)}


@server.tool(title="分析模型指纹", annotations=read_only, structured_output=True)
def score_model_fingerprint(
    replies: Annotated[list[ProbeReply], Field(min_length=1, max_length=3)],
) -> dict[str, Any]:
    """对 1–3 条原始回复进行本地模型指纹评分。仅在三个有效样本时提供参考库内置信度。"""
    normalized = {reply.text.strip() for reply in replies}
    if "" in normalized or len(normalized) != len(replies):
        raise ToolError("请提交非空、彼此独立的模型回答。")

    detector = load_reference()
    result = detector.analyze(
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
        "reference_built_at": detector.built_at,
        "reference_sha256": DETECTOR_SHA256,
        "interpretation": "候选排序只覆盖参考库。置信度表示库内匹配，无法独立认证模型身份。",
    }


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

"""Verify the standalone plugin through its declared stdio MCP entry point."""

import asyncio
import json
from pathlib import Path
import random
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def verify():
    root = Path(__file__).resolve().parents[1]
    marketplace = json.loads((root / ".agents/plugins/marketplace.json").read_bytes())
    (entry,) = marketplace["plugins"]
    package = root / entry["source"]["path"]
    manifest = json.loads((package / "plugin.json").read_bytes())
    assert manifest["name"] == entry["name"] == "current-chat-fingerprint"
    assert (package / "skills/current-chat-fingerprint/SKILL.md").is_file()

    config = json.loads((package / "mcp.json").read_bytes())["mcpServers"][entry["name"]]
    assert config["type"] == "stdio" and config["cwd"] == "${PLUGIN_ROOT}"
    parameters = StdioServerParameters(command=sys.executable, args=config["args"], cwd=str(package))
    randomizer = random.Random(92133)
    async with stdio_client(parameters) as (reader, writer):
        async with ClientSession(reader, writer) as client:
            initialized = await client.initialize()
            assert initialized.server_info.name == manifest["name"], initialized
            assert initialized.server_info.version == manifest["version"], initialized
            listed = await client.list_tools()
            assert {tool.name for tool in listed.tools} == {"detect_current_chat_model"}

            current_tool = "detect_current_chat_model"
            started = await client.call_tool(current_tool)
            other_started = await client.call_tool(current_tool)
            assert not started.is_error and not other_started.is_error
            step = started.structured_content
            other = other_started.structured_content
            assert step["scope"] == "same_conversation"
            assert step["status"] == "awaiting_sample" and step["round"] == 1
            assert step["run_id"] != other["run_id"]
            reference_sha256 = step["reference_sha256"]

            crossed = await client.call_tool(current_tool, {
                "run_id": step["run_id"], "probe_id": other["probe_id"], "reply": "13, 22"
            })
            assert crossed.is_error, crossed

            for round_number in range(1, 4):
                assert step["round"] == round_number
                assert step["reference_sha256"] == reference_sha256
                expected = step["expected_count"]
                text = ", ".join(
                    str(randomizer.randint(1, 175) if index % 2 == 0 else randomizer.randint(181, 355))
                    for index in range(expected)
                )
                input_ = {"run_id": step["run_id"], "probe_id": step["probe_id"], "reply": text}
                outcome = await client.call_tool(current_tool, input_)
                assert not outcome.is_error, outcome
                next_step = outcome.structured_content
                # Retransmission must not skip a sample or run scoring twice.
                repeated_step = await client.call_tool(current_tool, input_)
                assert not repeated_step.is_error and repeated_step.structured_content == next_step
                step = next_step

            assert step["status"] == "completed" and step["scope"] == "same_conversation"
            assert step["reference_sha256"] == reference_sha256
            assert "session" in step
            assert step["used_replies"] == 3 and step["candidate"] and step["top_candidates"], step
            assert "probability" not in step
            assert all("probability" not in row for row in step["top_candidates"])

            step = other
            for tiny in ("12", "34", "56"):
                outcome = await client.call_tool(current_tool, {
                    "run_id": other["run_id"], "probe_id": step["probe_id"], "reply": tiny,
                })
                assert not outcome.is_error, outcome
                step = outcome.structured_content
            assert step["status"] == "completed" and step["ranking_status"] == "unscorable", step
            assert step["used_replies"] == 0 and step["candidate"] is None

    print("PASS: standalone marketplace, plugin manifest, MCP discovery, and three-round scoring")


if __name__ == "__main__":
    asyncio.run(verify())

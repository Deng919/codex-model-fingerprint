"""Run protocol checks against the same stdio entry point Cockpit registers."""

import asyncio
import random
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def verify():
    app = Path(__file__).with_name("server.py")
    parameters = StdioServerParameters(command=sys.executable, args=["-X", "utf8", str(app)])
    async with stdio_client(parameters) as (reader, writer):
        async with ClientSession(reader, writer) as client:
            initialized = await client.initialize()
            assert initialized.server_info.name == "cockpit-model-fingerprint", initialized
            listed = await client.list_tools()
            assert {tool.name for tool in listed.tools} == {
                "generate_fingerprint_challenges", "score_model_fingerprint", "open_fingerprint_panel"
            }
            challenge = await client.call_tool("generate_fingerprint_challenges")
            assert not challenge.is_error, challenge
            triples = challenge.structured_content["challenges"]
            assert len(triples) == 3
            assert all(item["prompt"] and item["expected_count"] > 0 for item in triples)

            randomizer = random.Random(92133)
            replies = []
            for _ in range(3):
                digits = [
                    randomizer.randint(1, 175) if index % 2 == 0 else randomizer.randint(181, 355)
                    for index in range(300)
                ]
                replies.append({"text": ", ".join(map(str, digits)), "expected_count": 300})

            for count in (1, 3):
                response = await client.call_tool("score_model_fingerprint", {"replies": replies[:count]})
                assert not response.is_error, response
                scored = response.structured_content
                assert scored["used_replies"] == count and scored["top_candidates"], scored
                assert (scored["probability"] is None) == (count == 1), scored
                assert scored["reference_sha256"].startswith("fcb574e118f6ed1a")

            insufficient = await client.call_tool(
                "score_model_fingerprint", {"replies": [{"text": "42", "expected_count": 300}]}
            )
            assert not insufficient.is_error, insufficient
            assert insufficient.structured_content["status"] == "unscorable"
            assert not insufficient.structured_content["top_candidates"]

            repeated = await client.call_tool("score_model_fingerprint", {"replies": [replies[0]] * 3})
            assert repeated.is_error, repeated

    print("PASS: MCP handshake, tools, challenge generation, 1/3-reply scoring, short and duplicate input")


if __name__ == "__main__":
    asyncio.run(verify())

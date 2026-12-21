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
                "generate_fingerprint_challenges", "score_model_fingerprint", "open_fingerprint_panel", "detect_current_chat_model"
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


            current_tool = "detect_current_chat_model"
            started = await client.call_tool(current_tool)
            other_started = await client.call_tool(current_tool)
            assert not started.is_error and not other_started.is_error
            step = started.structured_content
            other = other_started.structured_content
            assert step["scope"] == "same_conversation"
            assert step["status"] == "awaiting_sample" and step["round"] == 1
            assert step["run_id"] != other["run_id"]

            crossed = await client.call_tool(current_tool, {
                "run_id": step["run_id"], "probe_id": other["probe_id"], "reply": replies[0]["text"]
            })
            assert crossed.is_error, crossed

            for round_number in range(1, 4):
                assert step["round"] == round_number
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

    print("PASS: MCP handshake; offline scoring; same-dialogue 3-step chain, state isolation, replay and insufficient samples")


if __name__ == "__main__":
    asyncio.run(verify())

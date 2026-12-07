"""Example real-time OpenRCT2 player using Pydantic v2 + Google Antigravity SDK.

Prerequisites:
1. Launch OpenRCT2 with the Agent Bridge plugin:
     ./rct-agent-bridge/scripts/launch-openrct2.sh --mode gui
   (Ensure Agent Mode is set to 'Enabled (Real-Time Play)' in the Agent Bridge menu.)
2. Set GEMINI_API_KEY (https://aistudio.google.com/app/api-keys):
     export GEMINI_API_KEY=...
3. Run:
     uv run python examples/play_agent.py
   Or run the continuous real-time loop:
     ./rct-agent-py/.venv/bin/rct-agent-play --backend sdk --interval 15
"""

from __future__ import annotations

import asyncio
import os

from google.antigravity import Agent

from rct_agent import OpenRCT2Client
from rct_agent.runner import build_sdk_agent_config


async def main() -> None:
    host = os.environ.get("OPENRCT2_BRIDGE_HOST", "127.0.0.1")
    port = int(os.environ.get("OPENRCT2_BRIDGE_PORT", "9876"))
    user_data_path = os.environ.get("OPENRCT2_USER_DATA_PATH")
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")

    with OpenRCT2Client(host=host, port=port, user_data_path=user_data_path) as client:
        config = build_sdk_agent_config(
            client=client,
            host=host,
            port=port,
            user_data_path=user_data_path,
            tool_mode="mcp",
            api_key=api_key,
        )

        async with Agent(config) as agent:
            response = await agent.chat(
                "Inspect the current park, activate the relevant rct-* skills, "
                "and make one high-value improvement in real time."
            )
            report = await response.structured_output()
            print("Structured turn report:", report)


if __name__ == "__main__":
    asyncio.run(main())

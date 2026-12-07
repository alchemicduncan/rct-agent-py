# rct-agent-py

Python client, typed Pydantic models, and real-time autonomous agent runner for [OpenRCT2 Agent Bridge](https://github.com/alchemicduncan/openrct2-agent-bridge).

## Features
- **Async & Sync JSON-RPC Clients** (`AsyncOpenRCT2Client`, `OpenRCT2Client`) speaking directly to the OpenRCT2 Agent Bridge plugin over localhost TCP (`127.0.0.1:9876`).
- **Typed Pydantic v2 Models** for park state, rides, track capabilities, music, staff, guests, finances, research, and screenshots.
- **Live Real-Time & Headless Scenario Runner (`rct-agent-play`)** supporting both local `agy` CLI (`--backend agy-cli`) and the Google Antigravity Python SDK (`--backend sdk`), with session rotation, context compaction, automatic workspace skill loading, and isolated headless scenario play until win or loss.

## Quick Start
```bash
uv sync
uv run pytest

# Live GUI play (connects to running OpenRCT2 on 127.0.0.1:9876)
uv run rct-agent-play --backend agy-cli --interval 3

# List all discovered RCT1, RCT2, expansion, and custom scenarios
uv run rct-agent-play --list-scenarios
uv run rct-agent-play --list-scenarios --filter "forest"

# Headless mode (default stepped cadence: pauses during turns, advances 7 in-game days/turn @ 8x = ~4.3 turns/month!)
uv run rct-agent-play --headless --scenario "Forest Frontiers"

# Customize headless cadence (e.g., 5 days/turn for ~6 turns/month, or 0 for continuous real-time)
uv run rct-agent-play --headless --scenario "Arid Heights" --step-days 5 --game-speed 4
uv run rct-agent-play --headless --scenario "Crazy Castle" --step-days 0 --game-speed 2
```

Each headless run automatically saves the final `.park` file and a JSON scorecard report under `runs/headless/` (configurable via `--save-dir` or disabled with `--no-save`).

## Related Repos
- [`openrct2-agent-bridge`](https://github.com/alchemicduncan/openrct2-agent-bridge) — Stock OpenRCT2 plugin and 90+ tool MCP server.
- [`openrct2-agent-skills`](https://github.com/alchemicduncan/openrct2-agent-skills) — 13 modular OpenRCT2 gameplay & park design skills.

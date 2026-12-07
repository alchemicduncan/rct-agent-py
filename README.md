# rct-agent-py

Python client, typed Pydantic models, and real-time autonomous agent runner for [OpenRCT2 Agent Bridge](https://github.com/alchemicduncan/openrct2-agent-bridge).

## Features
- **Async & Sync JSON-RPC Clients** (`AsyncOpenRCT2Client`, `OpenRCT2Client`) speaking directly to the OpenRCT2 Agent Bridge plugin over localhost TCP (`127.0.0.1:9876`).
- **Typed Pydantic v2 Models** for park state, rides, track capabilities, music, staff, guests, finances, research, and screenshots.
- **Live Real-Time Runner (`rct-agent-play`)** supporting both local `agy` CLI (`--backend agy-cli`) and the Google Antigravity Python SDK (`--backend sdk`), with session rotation, context compaction, and automatic workspace skill loading.

## Quick Start
```bash
uv sync
uv run pytest
uv run rct-agent-play --backend agy-cli --interval 15
```

## Related Repos
- [`openrct2-agent-bridge`](https://github.com/alchemicduncan/openrct2-agent-bridge) — Stock OpenRCT2 plugin and 90+ tool MCP server.
- [`openrct2-agent-skills`](https://github.com/alchemicduncan/openrct2-agent-skills) — 12 modular OpenRCT2 gameplay & park design skills.

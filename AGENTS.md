# AGENTS.md

Guidelines for coding agents working in `rct-agent-py`.

## Repository Layout

- `src/rct_agent/` — Python 3.11+ client, Pydantic v2 models, Google Antigravity SDK tool bindings, headless scenario manager, and autonomous real-time/stepped runner (`.venv/`, managed with `uv`):
  - `client.py` — Sync (`OpenRCT2Client`) and async (`AsyncOpenRCT2Client`) TCP NDJSON JSON-RPC 2.0 clients + `OpenRCT2RpcError`.
  - `models.py` — Strict Pydantic v2 response and summary schemas (`ParkSummaryResult`, `MapOverviewResult`, `RideDetailsResult`, `HeadlessRunSummary`, etc.).
  - `agy.py` — `DEFAULT_SYSTEM_INSTRUCTIONS`, `AgentTurnReport`, native Python SDK tools (`build_agy_tools`), and MCP server config (`build_mcp_server_config`).
  - `scenarios.py` — OpenRCT2 `scenarios.idx` (`SIDX` v4/v9) binary index parser, scenario discovery & fuzzy resolution (`resolve_scenario`), isolated `HeadlessOpenRCT2Session` lifecycle manager, `.park` save export, and PNG overview renderer (`render_park_screenshot`).
  - `runner.py` — `rct-agent-play` CLI entrypoint supporting both GUI live play and stepped hyper-speed headless scenario runs with pre-fetched compact park snapshots.
- `tests/` — Unit, mock-bridge, property-based (`Hypothesis`), and live headless OpenRCT2 smoke/E2E tests (`.venv/bin/pytest`).
- `examples/` — Standalone usage examples.

## Architecture & Design Conventions

Follow the existing modular and SOLID conventions across `src/rct_agent/`:

- **Typed Wire Models (`src/rct_agent/models.py`):**
  Validate structured bridge responses through Pydantic v2 models (`client.call_model(Model, method, params)`). Keep optional/newer bridge fields backward-compatible with defaults so older bridge bundles do not break deserialization.
- **Transport Isolation (`src/rct_agent/client.py`):**
  Keep NDJSON framing, TCP connection lifecycle, and error mapping (`OpenRCT2RpcError`) encapsulated inside `OpenRCT2Client` and `AsyncOpenRCT2Client`. Do not open raw sockets in `runner.py` or `agy.py`.
- **Headless Session Isolation (`src/rct_agent/scenarios.py`):**
  Always launch headless `openrct2-cli` against an isolated temporary `user_data_path` (preserving the user's real OpenRCT2 `config.ini` and saves), pick a free TCP port cleanly (defaulting to `0` in tests so GUI port `9876` is never disturbed), copy exported `.park` saves out before tearing down the temp dir, and close subprocess/log handles deterministically in `stop()`.
- **Tool & Prompt Parity (`src/rct_agent/agy.py` + `src/rct_agent/runner.py`):**
  Keep `build_agy_tools(client)` aligned with the high-level MCP tools exposed by `openrct2-agent-bridge`, and use strict `snake_case` parameter names. Keep `_collect_turn_snapshot()` compact and resilient (never crash a turn if a secondary read call times out).
- **Skill-Driven Prompts:**
  Keep detailed domain tactics in `.agents/skills/rct-*/SKILL.md` rather than bloating `DEFAULT_SYSTEM_INSTRUCTIONS`; use `runner.py` turn prompts to surface concise live telemetry and point the agent to the right skill.

## Tooling & Best Practices

This project uses **Ruff**, **Pyright**, **pytest** (`pytest-cov`, `pytest-asyncio`, `pytest-xdist`), and **Hypothesis** (configured in `pyproject.toml`, synced via `uv sync --all-extras`). Do not introduce `black`, `flake8`, `isort`, or `pylint`.

### 1. Linting & Formatting (Ruff)

Run Ruff on all changed files (or the whole package) before finishing:

```bash
.venv/bin/ruff check src tests
.venv/bin/ruff format --check src tests
```

Use `.venv/bin/ruff check --fix src tests` and `.venv/bin/ruff format src tests` to apply safe fixes and consistent formatting (120-char line length, double quotes, sorted imports, modern Python 3.11+ syntax).

### 2. Static Type Checking (Pyright)

Pyright is configured in `pyproject.toml` (`typeCheckingMode = "standard"`, bundled Node.js via `pyright[nodejs]` so it runs offline):

```bash
.venv/bin/pyright src tests
```

- All newly created and refactored modules must pass Pyright with **0 errors**.
- Prefer `Protocol`, `dataclass`, Pydantic `BaseModel`, and concrete type annotations over untyped dicts or `Any`.
- Narrow optional values (`is not None`, `isinstance(...)`) rather than silencing type errors with `# type: ignore`.

### 3. Testing (pytest, pytest-xdist, pytest-cov, pytest-asyncio, Hypothesis)

Run tests in parallel with `pytest-xdist`:

```bash
.venv/bin/pytest -n auto
```

Check coverage with `pytest-cov`:

```bash
.venv/bin/pytest -n auto --cov=rct_agent --cov-report=term-missing:skip-covered
```

- **Async tests (`pytest-asyncio`):** `asyncio_mode = "auto"` is enabled in `pyproject.toml`. Write `async def test_...()` directly without manual event-loop boilerplate.
- **Property-based tests (`Hypothesis`):** Prefer `@given(...)` property tests for pure parsers and helpers such as `scenarios.idx` (`SIDX`) binary roundtrips, fuzzy scenario name matching, CLI JSON parsing, and NDJSON line framing.
- **Isolation:** Keep unit and mock-bridge tests fast and deterministic without requiring a live OpenRCT2 process; gate real headless OpenRCT2 tests so they gracefully skip when local game data or `openrct2-cli` is unavailable.

## Definition of Done for Code Changes

Before committing or handing off changes:

1. `.venv/bin/ruff check src tests` passes with **0 errors** on all touched files.
2. `.venv/bin/ruff format --check src tests` reports no formatting diffs on touched files.
3. `.venv/bin/pyright src tests` passes with **0 errors**.
4. `.venv/bin/pytest -n auto` passes (including `test_real_headless_session_smoke` when touching `scenarios.py`, `runner.py`, or bridge interactions).
5. Never commit unrelated working-tree artifacts (`.coverage`, `.hypothesis/`, `.ruff_cache/`, `*.park`, `*.png`, `*.log`, `runs/`).

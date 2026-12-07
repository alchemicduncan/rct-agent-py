from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from .agy import (
    AgentTurnReport,
    DEFAULT_SYSTEM_INSTRUCTIONS,
    build_agy_tools,
    build_mcp_server_config,
)
from .client import OpenRCT2Client, OpenRCT2RpcError

BackendKind = Literal["auto", "agy-cli", "sdk"]


class AgyCliTurnResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    conversation_id: str | None = None
    status: str = "UNKNOWN"
    response: str = ""
    duration_seconds: float | None = None
    num_turns: int | None = None
    structured_output: dict[str, Any] | None = None
    usage: dict[str, Any] | None = None


def parse_agy_cli_output(raw_stdout: str) -> tuple[AgyCliTurnResult, AgentTurnReport | None]:
    """Parse JSON stdout from `agy --print --output-format json --json-schema ...` into Pydantic models."""
    lines = [ln.strip() for ln in raw_stdout.splitlines() if ln.strip()]
    if not lines:
        raise ValueError("Empty output from agy CLI")
    # The final non-empty JSON line is the result envelope
    payload: dict[str, Any] | None = None
    for line in reversed(lines):
        if line.startswith("{"):
            try:
                payload = json.loads(line)
                break
            except json.JSONDecodeError:
                continue
    if payload is None:
        raise ValueError(f"Could not find JSON object in agy CLI output: {raw_stdout[:300]}")

    cli_res = AgyCliTurnResult.model_validate(payload)
    report: AgentTurnReport | None = None
    if cli_res.structured_output is not None:
        report = AgentTurnReport.model_validate(cli_res.structured_output)
    return cli_res, report


def _load_dotenv_if_present() -> None:
    """Lightweight .env loader (does not overwrite existing env vars)."""
    candidates = [
        Path.cwd() / ".env",
        Path(__file__).resolve().parents[2] / ".env",
        Path(__file__).resolve().parents[3] / ".env",
    ]
    for env_path in candidates:
        if not env_path.is_file():
            continue
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val


def _build_turn_prompt(
    turn: int,
    bridge_mode: str,
    is_first_agy_turn: bool = False,
    handoff_note: str | None = None,
) -> str:
    prefix = ""
    if is_first_agy_turn:
        prefix = f"{DEFAULT_SYSTEM_INSTRUCTIONS}\n\n"
    if handoff_note:
        prefix += f"Previous session handoff summary: {handoff_note}\n\n"

    if bridge_mode == "observe_only":
        return (
            f"{prefix}Turn {turn} (Observe Only mode): Call `get_park_summary` and `get_guest_summary` "
            "via the openrct2 MCP server to monitor park health and report your recommended next action "
            "without modifying anything."
        )
    if turn == 1 or handoff_note:
        return (
            f"{prefix}Turn {turn}: Inspect the live park in parallel (`get_park_summary`, `get_objective_progress`, "
            "`get_map_overview`, `list_rides`, `list_available_rides`, `list_scenery_groups`, `list_staff`, "
            "`get_guest_summary`). Load `rct-scenario-objectives` plus other relevant `rct-*` workspace skills "
            "before building or tuning, and execute 2-4 concrete, budget-safe real-time improvements directly "
            "advancing the scenario objective."
        )
    return (
        f"{prefix}Turn {turn}: Check updated park state in parallel (`get_park_summary`, `get_objective_progress`, "
        "`get_guest_summary`, `list_rides`, `list_staff`, `get_events`, and periodically `audit_park_hygiene`). "
        "Keep Park Rating high (800–999 — if < 750, fix rating causes FIRST!) and execute 2-4 concrete, "
        "budget-safe real-time improvements that actively advance the scenario objective before the deadline "
        "(activating `rct-scenario-objectives` and the relevant `rct-*` skill for coasters/pre-builts, "
        "specialty rides, themed lands, paths, landscaping, theming, architecture, ride ops, finances, "
        "staff/guests, or visual QA)."
    )


async def _run_agy_cli_turn(
    *,
    prompt: str,
    conversation_id: str | None,
    model: str | None,
    effort: str,
    schema_json: str,
    port: int,
    host: str,
    user_data_path: str | None,
) -> tuple[AgyCliTurnResult, AgentTurnReport | None]:
    agy_bin = shutil.which("agy")
    if not agy_bin:
        raise RuntimeError(
            "Could not find `agy` on PATH. Install Antigravity CLI or use --backend sdk with GEMINI_API_KEY."
        )

    cmd = [
        agy_bin,
        "--print",
        prompt,
        "--dangerously-skip-permissions",
        "--disable-slash-commands",
        "--output-format",
        "json",
        "--json-schema",
        schema_json,
        "--effort",
        effort,
    ]
    if conversation_id:
        cmd.extend(["--conversation", conversation_id])
    if model:
        cmd.extend(["--model", model])

    env = os.environ.copy()
    env["OPENRCT2_BRIDGE_HOST"] = host
    env["OPENRCT2_BRIDGE_PORT"] = str(port)
    if user_data_path:
        env["OPENRCT2_USER_DATA_PATH"] = user_data_path

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
    )
    stdout_bytes, stderr_bytes = await proc.communicate()
    stdout_text = stdout_bytes.decode("utf-8", errors="replace")
    stderr_text = stderr_bytes.decode("utf-8", errors="replace")

    if proc.returncode != 0:
        raise RuntimeError(
            f"agy CLI exited with code {proc.returncode}.\nstderr:\n{stderr_text[-800:]}\nstdout:\n{stdout_text[-400:]}"
        )

    return parse_agy_cli_output(stdout_text)


def _resolve_backend(backend: BackendKind, vertex: bool) -> Literal["agy-cli", "sdk"]:
    if backend != "auto":
        return backend
    if vertex or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
        return "sdk"
    if shutil.which("agy"):
        return "agy-cli"
    return "sdk"


def _find_skills_dir() -> Path | None:
    """Locate the workspace `.agents/skills` directory containing our modular RCT skills."""
    candidates = [
        Path.cwd() / ".agents" / "skills",
        Path(__file__).resolve().parents[3] / ".agents" / "skills",
    ]
    for p in candidates:
        if p.is_dir():
            return p
    return None


def build_sdk_agent_config(
    *,
    client: OpenRCT2Client,
    host: str = "127.0.0.1",
    port: int = 9876,
    user_data_path: str | None = None,
    tool_mode: Literal["mcp", "python"] = "mcp",
    vertex: bool = False,
    project: str | None = None,
    location: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    skills_dir: str | Path | None = None,
    compaction_token_threshold: int = 60_000,
) -> Any:
    """Build a production-ready Google Antigravity SDK `LocalAgentConfig` for OpenRCT2.

    Mounts all workspace `.agents/skills/rct-*` skills via `skills_paths`, connects to the
    90-tool `openrct2` MCP server (with multimodal PNG `capture_view` support) or Python tools,
    enables autonomous execution with safe tool restrictions, and configures history compaction.
    """
    from google.antigravity import LocalAgentConfig, types

    resolved_skills = Path(skills_dir) if skills_dir is not None else _find_skills_dir()
    disabled_builtins = [
        types.BuiltinTools.CREATE_FILE,
        types.BuiltinTools.EDIT_FILE,
        types.BuiltinTools.RUN_COMMAND,
        types.BuiltinTools.ASK_QUESTION,
        types.BuiltinTools.SEARCH_WEB,
        types.BuiltinTools.READ_URL_CONTENT,
        types.BuiltinTools.GENERATE_IMAGE,
    ]

    config_kwargs: dict[str, Any] = {
        "system_instructions": DEFAULT_SYSTEM_INSTRUCTIONS,
        "response_schema": AgentTurnReport,
        "capabilities": types.CapabilitiesConfig(
            agent_behavior=types.AgentBehavior.AUTONOMOUS,
            disabled_tools=disabled_builtins,
        ),
        "compaction_config": types.CompactionConfig(
            token_threshold=compaction_token_threshold,
        ),
    }

    if resolved_skills is not None and resolved_skills.is_dir():
        config_kwargs["skills_paths"] = [str(resolved_skills)]

    if tool_mode == "python":
        config_kwargs["tools"] = build_agy_tools(client)
    else:
        config_kwargs["mcp_servers"] = [
            build_mcp_server_config(
                host=host,
                port=port,
                user_data_path=user_data_path,
            )
        ]

    if model:
        config_kwargs["model"] = model

    if vertex:
        config_kwargs["vertex"] = True
        if project:
            config_kwargs["project"] = project
        if location:
            config_kwargs["location"] = location
        if api_key:
            config_kwargs["api_key"] = api_key
    elif api_key:
        config_kwargs["api_key"] = api_key

    return LocalAgentConfig(**config_kwargs)


async def run_realtime_loop(
    *,
    backend: BackendKind,
    host: str,
    port: int,
    user_data_path: str | None,
    interval_seconds: float,
    max_turns: int | None,
    vertex: bool,
    project: str | None,
    location: str | None,
    model: str | None,
    effort: str,
    conversation_id: str | None,
    rotate_every: int = 8,
    tool_mode: Literal["mcp", "python"] = "mcp",
) -> None:
    _load_dotenv_if_present()
    chosen = _resolve_backend(backend, vertex)
    print(f"[rct-agent] Backend: {chosen} | Bridge: {host}:{port}", flush=True)

    client = OpenRCT2Client(host=host, port=port, user_data_path=user_data_path)

    if chosen == "agy-cli":
        schema_json = json.dumps(AgentTurnReport.model_json_schema(), separators=(",", ":"))
        active_conv_id = conversation_id
        turns_in_conv = 0
        last_handoff: str | None = None
        turn = 0
        try:
            while max_turns is None or turn < max_turns:
                try:
                    status = client.call_raw("get_game_status")
                except (ConnectionError, OSError, OpenRCT2RpcError) as exc:
                    print(f"[rct-agent] Waiting for OpenRCT2 bridge ({exc})...", flush=True)
                    await asyncio.sleep(3.0)
                    continue

                bridge = status.get("bridge", {})
                bridge_mode = bridge.get("mode", "disabled")
                game_mode = status.get("game_mode", "title")

                if bridge_mode == "disabled":
                    print("[rct-agent] Agent disabled in OpenRCT2 menu; waiting...", flush=True)
                    await asyncio.sleep(3.0)
                    continue

                if game_mode != "normal":
                    print(f"[rct-agent] Waiting for park load (current screen: {game_mode})...", flush=True)
                    await asyncio.sleep(3.0)
                    continue

                if rotate_every > 0 and turns_in_conv >= rotate_every:
                    print(
                        f"[rct-agent] Rotating agy conversation after {turns_in_conv} turns to keep latency fast.",
                        flush=True,
                    )
                    active_conv_id = None
                    turns_in_conv = 0

                turn += 1
                is_fresh = active_conv_id is None
                prompt = _build_turn_prompt(
                    turn,
                    bridge_mode,
                    is_first_agy_turn=is_fresh,
                    handoff_note=last_handoff if is_fresh else None,
                )
                print(
                    f"\n[rct-agent] === Turn {turn} (agy-cli, bridge={bridge_mode}) ===",
                    flush=True,
                )
                cli_res, report = await _run_agy_cli_turn(
                    prompt=prompt,
                    conversation_id=active_conv_id,
                    model=model,
                    effort=effort,
                    schema_json=schema_json,
                    port=port,
                    host=host,
                    user_data_path=user_data_path,
                )
                if cli_res.conversation_id:
                    active_conv_id = cli_res.conversation_id
                turns_in_conv += 1

                dur = f"{cli_res.duration_seconds:.1f}s" if cli_res.duration_seconds else "?"
                if report:
                    last_handoff = (
                        f"Rating={report.park_rating}, Cash={report.cash}, Guests={report.guests}. "
                        f"Recent: {'; '.join(report.actions_taken[-2:])}. Next priority: {report.next_priority}"
                    )
                    print(f"[rct-agent] Turn {turn} done in {dur} (conv={active_conv_id}):", flush=True)
                    print(report.model_dump_json(indent=2), flush=True)
                else:
                    print(f"[rct-agent] Turn {turn} done in {dur}: {cli_res.response}", flush=True)

                if max_turns is None or turn < max_turns:
                    await asyncio.sleep(interval_seconds)
        finally:
            client.close()
        return

    # --- Google Antigravity Python SDK backend ---
    from google.antigravity import Agent

    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not vertex and not api_key:
        print(
            "Missing GEMINI_API_KEY for --backend sdk.\n"
            "Get a Gemini API key at: https://aistudio.google.com/app/api-keys\n"
            "Then export GEMINI_API_KEY='...' (or add it to .env in this repo) and re-run.\n"
            "Alternatively, pass --vertex (ADC or Express API key) or --backend agy-cli.",
            file=sys.stderr,
        )
        sys.exit(1)

    skills_dir = _find_skills_dir()
    print(
        f"[rct-agent] SDK tool mode: {tool_mode} | Skills: {skills_dir or 'none'}",
        flush=True,
    )
    config = build_sdk_agent_config(
        client=client,
        host=host,
        port=port,
        user_data_path=user_data_path,
        tool_mode=tool_mode,
        vertex=vertex,
        project=project,
        location=location,
        model=model,
        api_key=api_key,
        skills_dir=skills_dir,
    )

    turn = 0
    try:
        async with Agent(config) as agent:
            while max_turns is None or turn < max_turns:
                try:
                    status = client.call_raw("get_game_status")
                except (ConnectionError, OSError, OpenRCT2RpcError) as exc:
                    print(f"[rct-agent] Waiting for OpenRCT2 bridge ({exc})...", flush=True)
                    await asyncio.sleep(3.0)
                    continue

                bridge = status.get("bridge", {})
                bridge_mode = bridge.get("mode", "disabled")
                game_mode = status.get("game_mode", "title")

                if bridge_mode == "disabled":
                    print("[rct-agent] Agent disabled in OpenRCT2 menu; waiting...", flush=True)
                    await asyncio.sleep(3.0)
                    continue

                if game_mode != "normal":
                    print(f"[rct-agent] Waiting for park load (current screen: {game_mode})...", flush=True)
                    await asyncio.sleep(3.0)
                    continue

                turn += 1
                prompt = _build_turn_prompt(turn, bridge_mode)
                print(f"\n[rct-agent] === Turn {turn} (sdk, bridge={bridge_mode}) ===", flush=True)
                response = await agent.chat(prompt)
                raw_report = await response.structured_output()
                if raw_report:
                    report = AgentTurnReport.model_validate(raw_report)
                    print(report.model_dump_json(indent=2), flush=True)
                else:
                    print(f"[rct-agent] Response: {await response.text()}", flush=True)

                if max_turns is None or turn < max_turns:
                    await asyncio.sleep(interval_seconds)
    finally:
        client.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run a continuous real-time OpenRCT2 agent (local `agy` CLI + MCP or Python Antigravity SDK)."
    )
    parser.add_argument(
        "--backend",
        choices=["auto", "agy-cli", "sdk"],
        default="auto",
        help="Backend: 'agy-cli' (uses local agy login/quota + openrct2 MCP), 'sdk' (uses GEMINI_API_KEY/Vertex), or 'auto' (default)",
    )
    parser.add_argument("--host", default=os.environ.get("OPENRCT2_BRIDGE_HOST", "127.0.0.1"))
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get("OPENRCT2_BRIDGE_PORT", "9876"))
    )
    parser.add_argument("--user-data-path", default=os.environ.get("OPENRCT2_USER_DATA_PATH"))
    parser.add_argument(
        "--interval",
        type=float,
        default=3.0,
        help="Seconds to wait between autonomous turns in real-time play (default: 3)",
    )
    parser.add_argument(
        "--max-turns",
        type=int,
        default=None,
        help="Optional max turns before exiting (default: run continuously)",
    )
    parser.add_argument(
        "--effort",
        choices=["low", "medium", "high"],
        default="low",
        help="Reasoning effort for agy-cli turns (default: low for fast real-time play)",
    )
    parser.add_argument(
        "--conversation",
        default=None,
        help="Optional existing agy conversation ID to resume",
    )
    parser.add_argument(
        "--rotate-every",
        type=int,
        default=8,
        help="Rotate agy-cli conversation every N turns to keep turn latency fast (0 to disable, default: 8)",
    )
    parser.add_argument("--vertex", action="store_true", help="Use Vertex AI authentication (sdk backend)")
    parser.add_argument("--project", default=os.environ.get("GOOGLE_CLOUD_PROJECT"))
    parser.add_argument("--location", default=os.environ.get("GOOGLE_CLOUD_LOCATION", "us-central1"))
    parser.add_argument("--model", default=None, help="Optional model override")
    parser.add_argument(
        "--tool-mode",
        choices=["mcp", "python"],
        default="mcp",
        help="SDK tool transport: 'mcp' (90-tool openrct2 MCP server w/ multimodal PNG capture_view, default) or 'python' (native Python tools)",
    )

    args = parser.parse_args()
    try:
        asyncio.run(
            run_realtime_loop(
                backend=args.backend,
                host=args.host,
                port=args.port,
                user_data_path=args.user_data_path,
                interval_seconds=args.interval,
                max_turns=args.max_turns,
                vertex=args.vertex,
                project=args.project,
                location=args.location,
                model=args.model,
                effort=args.effort,
                conversation_id=args.conversation,
                rotate_every=args.rotate_every,
                tool_mode=args.tool_mode,
            )
        )
    except KeyboardInterrupt:
        print("\n[rct-agent] Stopped.")


if __name__ == "__main__":
    main()

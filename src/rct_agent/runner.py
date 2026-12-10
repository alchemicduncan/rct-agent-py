from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict

from .agy import (
    DEFAULT_SYSTEM_INSTRUCTIONS,
    AgentTurnReport,
    build_agy_tools,
    build_mcp_server_config,
)
from .client import OpenRCT2Client, OpenRCT2RpcError
from .models import HeadlessRunSummary
from .prompts import build_turn_prompt as _build_turn_prompt
from .prompts import collect_turn_snapshot as _collect_turn_snapshot
from .reporting import (
    build_run_summary as _build_run_summary,
)
from .reporting import (
    classify_scenario_outcome,
)
from .reporting import (
    format_date as _format_date,
)
from .reporting import (
    format_money as _format_money,
)
from .reporting import (
    format_timelapse_label as _format_timelapse_label,
)
from .reporting import (
    print_final_banner as _print_final_banner,
)
from .scenarios import (
    HeadlessOpenRCT2Session,
    ScenarioInfo,
    ScenarioResolutionError,
    discover_scenarios,
    resolve_scenario,
)
from .timelapse import RawRpcClient, TimelapseRecorder

BackendKind = Literal["auto", "agy-cli", "sdk"]
NON_TERMINAL_OBJECTIVES = {"haveFun", "buildTheBest", "none"}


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


async def _wait_between_turns(
    *,
    client: RawRpcClient,
    session: HeadlessOpenRCT2Session | None,
    interval_seconds: float,
    step_days: int,
    game_speed: int,
    stop_on_scenario_end: bool,
    rescue_mode: bool = False,
) -> tuple[Literal["won", "lost", "process_exited"] | None, str]:
    """Wait or step simulation between turns, exiting early the instant a scenario wins/fails."""
    if step_days > 0:
        if session is not None and not session.is_alive():
            return "process_exited", "unknown"
        effective_days = min(step_days, 3) if rescue_mode else step_days
        try:
            step_res = await asyncio.to_thread(
                client.call_raw,
                "step_simulation",
                {
                    "days": effective_days,
                    "speed": game_speed,
                    "pause_after": True,
                    "stop_on_scenario_end": stop_on_scenario_end,
                },
                timeout=180.0,
            )
            sc_status = step_res.get("scenario_status") or (step_res.get("park_summary") or {}).get(
                "scenario_status", "inProgress"
            )
            park_after = step_res.get("park_summary") or {}
            rescue_tag = " [rescue cadence]" if rescue_mode and effective_days < step_days else ""
            print(
                f"[rct-agent] Stepped {step_res.get('days_advanced', 0)}d{rescue_tag} "
                f"-> date={_format_date(park_after.get('date'))} | "
                f"guests={park_after.get('guests', '?')} | rating={park_after.get('park_rating', '?')} | "
                f"status={sc_status}",
                flush=True,
            )
            if stop_on_scenario_end:
                terminal = classify_scenario_outcome(sc_status)
                if terminal is not None:
                    return terminal, sc_status
            return None, sc_status
        except (ConnectionError, OSError, OpenRCT2RpcError) as exc:
            if session is not None and not session.is_alive():
                return "process_exited", "unknown"
            print(f"[rct-agent] Warning: step_simulation failed ({exc}); falling back to wait.", flush=True)

    # Continuous real-time wait with 1s polling for fast win/loss detection
    remaining = max(0.0, interval_seconds)
    last_status = "inProgress"
    while remaining > 0:
        chunk = min(1.0, remaining)
        await asyncio.sleep(chunk)
        remaining -= chunk
        if session is not None and not session.is_alive():
            return "process_exited", last_status
        if stop_on_scenario_end:
            try:
                st = client.call_raw("get_game_status", timeout=2.0)
                last_status = st.get("scenario_status", last_status)
                terminal = classify_scenario_outcome(last_status)
                if terminal is not None:
                    return terminal, last_status
            except (ConnectionError, OSError, OpenRCT2RpcError):
                pass
    return None, last_status


class BridgeLoopClient(RawRpcClient, Protocol):
    """Minimal bridge client interface required by the autonomous runner loop."""

    def close(self) -> None: ...


@dataclass(frozen=True)
class TurnExecution:
    """Normalized output of a single agent turn regardless of backend."""

    report: AgentTurnReport | None
    raw_text: str = ""
    label_suffix: str = ""


class TurnBackend(Protocol):
    """Strategy protocol encapsulating one agent backend (`agy-cli` or Python SDK)."""

    name: str

    async def __aenter__(self) -> TurnBackend: ...

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None: ...

    def prepare_turn(self, turn: int) -> tuple[bool, str | None, bool]:
        """Return `(is_first_system_turn, handoff_note, include_map_overview)`."""
        ...

    async def run_turn(self, prompt: str) -> TurnExecution: ...


class AgyCliBackend:
    """TurnBackend strategy delegating each turn to the local `agy` CLI subprocess."""

    name = "agy-cli"

    def __init__(
        self,
        *,
        host: str,
        port: int,
        user_data_path: str | None,
        model: str | None,
        effort: str,
        conversation_id: str | None,
        rotate_every: int,
    ) -> None:
        self._host = host
        self._port = port
        self._user_data_path = user_data_path
        self._model = model
        self._effort = effort
        self._active_conv_id = conversation_id
        self._rotate_every = rotate_every
        self._turns_in_conv = 0
        self._last_handoff: str | None = None
        self._schema_json = json.dumps(AgentTurnReport.model_json_schema(), separators=(",", ":"))

    async def __aenter__(self) -> AgyCliBackend:
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None

    def prepare_turn(self, turn: int) -> tuple[bool, str | None, bool]:
        if self._rotate_every > 0 and self._turns_in_conv >= self._rotate_every:
            print(
                f"[rct-agent] Rotating agy conversation after {self._turns_in_conv} turns to keep latency fast.",
                flush=True,
            )
            self._active_conv_id = None
            self._turns_in_conv = 0
        is_fresh = self._active_conv_id is None
        return is_fresh, (self._last_handoff if is_fresh else None), (turn == 1 or is_fresh)

    async def run_turn(self, prompt: str) -> TurnExecution:
        cli_res, report = await _run_agy_cli_turn(
            prompt=prompt,
            conversation_id=self._active_conv_id,
            model=self._model,
            effort=self._effort,
            schema_json=self._schema_json,
            port=self._port,
            host=self._host,
            user_data_path=self._user_data_path,
        )
        if cli_res.conversation_id:
            self._active_conv_id = cli_res.conversation_id
        self._turns_in_conv += 1
        if report is not None:
            self._last_handoff = (
                f"Rating={report.park_rating}, Cash={report.cash}, Guests={report.guests}. "
                f"Recent: {'; '.join(report.actions_taken[-2:])}. Next priority: {report.next_priority}"
            )
        suffix = f" (conv={self._active_conv_id})" if report is not None else ""
        return TurnExecution(report=report, raw_text=cli_res.response, label_suffix=suffix)


class SdkAgentBackend:
    """TurnBackend strategy running turns via the Google Antigravity Python SDK."""

    name = "sdk"

    def __init__(
        self,
        *,
        client: OpenRCT2Client,
        host: str,
        port: int,
        user_data_path: str | None,
        tool_mode: Literal["mcp", "python"],
        vertex: bool,
        project: str | None,
        location: str | None,
        model: str | None,
    ) -> None:
        self._client = client
        self._host = host
        self._port = port
        self._user_data_path = user_data_path
        self._tool_mode: Literal["mcp", "python"] = tool_mode
        self._vertex = vertex
        self._project = project
        self._location = location
        self._model = model
        self._agent_cm: Any = None
        self._agent: Any = None

    async def __aenter__(self) -> SdkAgentBackend:
        from google.antigravity import Agent

        api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if not self._vertex and not api_key:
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
            f"[rct-agent] SDK tool mode: {self._tool_mode} | Skills: {skills_dir or 'none'}",
            flush=True,
        )
        config = build_sdk_agent_config(
            client=self._client,
            host=self._host,
            port=self._port,
            user_data_path=self._user_data_path,
            tool_mode=self._tool_mode,
            vertex=self._vertex,
            project=self._project,
            location=self._location,
            model=self._model,
            api_key=api_key,
            skills_dir=skills_dir,
        )
        self._agent_cm = Agent(config)
        self._agent = await self._agent_cm.__aenter__()
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._agent_cm is not None:
            await self._agent_cm.__aexit__(exc_type, exc, tb)
            self._agent_cm = None
            self._agent = None

    def prepare_turn(self, turn: int) -> tuple[bool, str | None, bool]:
        return False, None, (turn == 1)

    async def run_turn(self, prompt: str) -> TurnExecution:
        response = await self._agent.chat(prompt)
        raw_report = await response.structured_output()
        if raw_report:
            return TurnExecution(report=AgentTurnReport.model_validate(raw_report))
        return TurnExecution(report=None, raw_text=await response.text())


@dataclass
class RunnerConfig:
    """Configuration bundle for `run_realtime_loop`."""

    backend: BackendKind = "auto"
    host: str = "127.0.0.1"
    port: int = 9876
    user_data_path: str | None = None
    interval_seconds: float = 3.0
    max_turns: int | None = None
    vertex: bool = False
    project: str | None = None
    location: str | None = None
    model: str | None = None
    effort: str = "low"
    conversation_id: str | None = None
    rotate_every: int = 8
    tool_mode: Literal["mcp", "python"] = "mcp"
    stop_on_scenario_end: bool = False
    step_days: int = 0
    game_speed: int = 2
    save_dir: Path | None = None
    save_results: bool = True
    timelapse: bool = False
    timelapse_every: int = 1
    timelapse_fps: float = 5.0
    timelapse_zoom: int = 2
    timelapse_width: int = 1200
    keep_timelapse_frames: bool = False


async def run_realtime_loop(
    *,
    config: RunnerConfig | None = None,
    backend: BackendKind = "auto",
    host: str = "127.0.0.1",
    port: int = 9876,
    user_data_path: str | None = None,
    interval_seconds: float = 3.0,
    max_turns: int | None = None,
    vertex: bool = False,
    project: str | None = None,
    location: str | None = None,
    model: str | None = None,
    effort: str = "low",
    conversation_id: str | None = None,
    rotate_every: int = 8,
    tool_mode: Literal["mcp", "python"] = "mcp",
    stop_on_scenario_end: bool = False,
    headless_session: HeadlessOpenRCT2Session | None = None,
    scenario: ScenarioInfo | None = None,
    step_days: int = 0,
    game_speed: int = 2,
    save_dir: Path | None = None,
    save_results: bool = True,
    timelapse: bool = False,
    timelapse_every: int = 1,
    timelapse_fps: float = 5.0,
    timelapse_zoom: int = 2,
    timelapse_width: int = 1200,
    keep_timelapse_frames: bool = False,
    client: BridgeLoopClient | None = None,
    turn_backend: TurnBackend | None = None,
) -> HeadlessRunSummary | None:
    cfg = config or RunnerConfig(
        backend=backend,
        host=host,
        port=port,
        user_data_path=user_data_path,
        interval_seconds=interval_seconds,
        max_turns=max_turns,
        vertex=vertex,
        project=project,
        location=location,
        model=model,
        effort=effort,
        conversation_id=conversation_id,
        rotate_every=rotate_every,
        tool_mode=tool_mode,
        stop_on_scenario_end=stop_on_scenario_end,
        step_days=step_days,
        game_speed=game_speed,
        save_dir=save_dir,
        save_results=save_results,
        timelapse=timelapse,
        timelapse_every=timelapse_every,
        timelapse_fps=timelapse_fps,
        timelapse_zoom=timelapse_zoom,
        timelapse_width=timelapse_width,
        keep_timelapse_frames=keep_timelapse_frames,
    )
    _load_dotenv_if_present()
    chosen = turn_backend.name if turn_backend is not None else _resolve_backend(cfg.backend, cfg.vertex)
    is_headless = headless_session is not None
    effective_stop = cfg.stop_on_scenario_end or is_headless
    effective_port = headless_session.port if headless_session is not None else cfg.port
    effective_user_data = (
        str(headless_session.temp_dir)
        if headless_session is not None and headless_session.temp_dir is not None
        else cfg.user_data_path
    )

    mode_label = f"headless ({scenario.name})" if is_headless and scenario else "live"
    cadence_label = (
        f"step={cfg.step_days}d @ speed={cfg.game_speed}"
        if cfg.step_days > 0
        else f"continuous @ speed={cfg.game_speed}, interval={cfg.interval_seconds}s"
    )
    print(
        f"[rct-agent] Mode: {mode_label} ({cadence_label}) | Backend: {chosen} | Bridge: {cfg.host}:{effective_port}",
        flush=True,
    )
    if is_headless and chosen == "agy-cli" and effective_port != 9876:
        print(
            f"[rct-agent] Note: default port 9876 was busy, so headless OpenRCT2 bound to {effective_port}. "
            "If `agy` reuses a background MCP server on 9876, stop the GUI OpenRCT2 or pass --backend sdk.",
            flush=True,
        )

    owns_client = client is None
    active_client: BridgeLoopClient = (
        client
        if client is not None
        else OpenRCT2Client(host=cfg.host, port=effective_port, user_data_path=effective_user_data)
    )
    started_at = time.monotonic()
    turn = 0
    final_outcome: Literal["won", "lost", "max_turns", "interrupted", "process_exited"] | None = None
    last_scenario_status = "inProgress"
    scenario_name = scenario.name if scenario else None
    timelapse_recorder: TimelapseRecorder | None = None
    safe_timelapse_every = max(1, cfg.timelapse_every)
    if cfg.timelapse and is_headless and cfg.save_results:
        frames_dir = (
            (headless_session.temp_dir / "timelapse_frames")
            if headless_session is not None and headless_session.temp_dir is not None
            else None
        )
        timelapse_recorder = TimelapseRecorder(
            frames_dir=frames_dir,
            zoom=cfg.timelapse_zoom,
            max_width=cfg.timelapse_width,
            fps=cfg.timelapse_fps,
            keep_frames=cfg.keep_timelapse_frames,
        )
        print(
            f"[rct-agent] Timelapse recording enabled (every {safe_timelapse_every} turn(s), "
            f"zoom={cfg.timelapse_zoom}, {cfg.timelapse_fps:.1f} fps, width<={cfg.timelapse_width}px)",
            flush=True,
        )

    def _capture_timelapse_snapshot(frame_turn: int, park_data: dict[str, Any] | None = None) -> None:
        if timelapse_recorder is None or headless_session is None or not headless_session.is_alive():
            return
        data = park_data
        if data is None:
            try:
                data = active_client.call_raw("get_park_summary", timeout=4.0)
            except Exception:
                data = {}
        label = _format_timelapse_label(scenario_name or "OpenRCT2 Park", frame_turn, data)
        captured = timelapse_recorder.capture_live(active_client, headless_session, label=label)
        if captured is not None:
            print(
                f"[rct-agent] Captured timelapse frame #{len(timelapse_recorder.frame_paths)} ({label})",
                flush=True,
            )

    if is_headless:
        try:
            init_park = active_client.call_raw("get_park_summary", timeout=5.0)
            scenario_name = init_park.get("scenario_name") or scenario_name
            obj_prog = init_park.get("objective_progress") or {}
            obj_type = obj_prog.get("objective_type") or (init_park.get("objective") or {}).get("type", "")
            print(
                f"[rct-agent] Loaded '{scenario_name}' | Date: {_format_date(init_park.get('date'))} | "
                f"Cash: {_format_money(init_park.get('cash'))} | Guests: {init_park.get('guests')} | "
                f"Rating: {init_park.get('park_rating')}",
                flush=True,
            )
            if obj_prog.get("summary"):
                print(f"[rct-agent] Objective: {obj_prog['summary']}", flush=True)
            if obj_type in NON_TERMINAL_OBJECTIVES:
                print(
                    f"[rct-agent] Warning: objective '{obj_type}' has no built-in win/loss trigger; "
                    "use --max-turns or Ctrl-C to stop.",
                    flush=True,
                )
            _capture_timelapse_snapshot(0, init_park)
        except Exception as exc:
            print(f"[rct-agent] Warning: could not read initial park summary ({exc})", flush=True)

    async def _prepare_stepped_turn() -> None:
        if cfg.step_days > 0:
            with contextlib.suppress(Exception):
                active_client.call_raw("set_paused", {"paused": True, "allow_build_while_paused": True}, timeout=3.0)

    if is_headless and cfg.step_days > 0:
        await _prepare_stepped_turn()

    if turn_backend is not None:
        active_backend: TurnBackend = turn_backend
    elif chosen == "agy-cli":
        active_backend = AgyCliBackend(
            host=cfg.host,
            port=effective_port,
            user_data_path=effective_user_data,
            model=cfg.model,
            effort=cfg.effort,
            conversation_id=cfg.conversation_id,
            rotate_every=cfg.rotate_every,
        )
    else:
        if not isinstance(active_client, OpenRCT2Client):
            raise TypeError("SdkAgentBackend requires an OpenRCT2Client instance")
        active_backend = SdkAgentBackend(
            client=active_client,
            host=cfg.host,
            port=effective_port,
            user_data_path=effective_user_data,
            tool_mode=cfg.tool_mode,
            vertex=cfg.vertex,
            project=cfg.project,
            location=cfg.location,
            model=cfg.model,
        )

    try:
        async with active_backend:
            while cfg.max_turns is None or turn < cfg.max_turns:
                if headless_session is not None and not headless_session.is_alive():
                    final_outcome = "process_exited"
                    break

                try:
                    status = active_client.call_raw("get_game_status")
                except (ConnectionError, OSError, OpenRCT2RpcError) as exc:
                    if headless_session is not None and not headless_session.is_alive():
                        final_outcome = "process_exited"
                        break
                    print(f"[rct-agent] Waiting for OpenRCT2 bridge ({exc})...", flush=True)
                    await asyncio.sleep(2.0)
                    continue

                last_scenario_status = status.get("scenario_status", last_scenario_status)
                if effective_stop:
                    terminal = classify_scenario_outcome(last_scenario_status)
                    if terminal is not None:
                        final_outcome = terminal
                        break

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

                await _prepare_stepped_turn()

                turn += 1
                is_first_system, handoff_note, include_map_overview = active_backend.prepare_turn(turn)
                live_snapshot = _collect_turn_snapshot(active_client, include_map_overview=include_map_overview)
                prompt = _build_turn_prompt(
                    turn,
                    bridge_mode,
                    is_first_agy_turn=is_first_system,
                    handoff_note=handoff_note,
                    headless=is_headless,
                    scenario_name=scenario_name,
                    step_days=cfg.step_days,
                    live_snapshot=live_snapshot,
                )
                print(
                    f"\n[rct-agent] === Turn {turn} ({active_backend.name}, bridge={bridge_mode}, "
                    f"date={_format_date(status.get('date'))}, status={last_scenario_status}) ===",
                    flush=True,
                )
                turn_t0 = time.monotonic()
                outcome_exec = await active_backend.run_turn(prompt)
                turn_elapsed = time.monotonic() - turn_t0

                dur = f"{turn_elapsed:.1f}s"
                if outcome_exec.report is not None:
                    print(f"[rct-agent] Turn {turn} done in {dur}{outcome_exec.label_suffix}:", flush=True)
                    print(outcome_exec.report.model_dump_json(indent=2), flush=True)
                else:
                    print(f"[rct-agent] Turn {turn} done in {dur}: {outcome_exec.raw_text}", flush=True)

                rescue_mode = False
                if effective_stop:
                    try:
                        post_status = active_client.call_raw("get_game_status", timeout=3.0)
                        last_scenario_status = post_status.get("scenario_status", last_scenario_status)
                        warn_days = post_status.get("park_rating_warning_days") or 0
                        if warn_days > 0 or (
                            outcome_exec.report is not None and 0 < outcome_exec.report.park_rating < 750
                        ):
                            rescue_mode = True
                        terminal = classify_scenario_outcome(last_scenario_status)
                        if terminal is not None:
                            final_outcome = terminal
                            break
                    except (ConnectionError, OSError, OpenRCT2RpcError):
                        if headless_session is not None and not headless_session.is_alive():
                            final_outcome = "process_exited"
                            break

                if cfg.max_turns is None or turn < cfg.max_turns:
                    wait_outcome, last_scenario_status = await _wait_between_turns(
                        client=active_client,
                        session=headless_session,
                        interval_seconds=cfg.interval_seconds,
                        step_days=cfg.step_days,
                        game_speed=cfg.game_speed,
                        stop_on_scenario_end=effective_stop,
                        rescue_mode=rescue_mode,
                    )
                    if wait_outcome is not None:
                        final_outcome = wait_outcome
                        break
                    if turn % safe_timelapse_every == 0:
                        _capture_timelapse_snapshot(turn)
            else:
                if cfg.max_turns is not None:
                    final_outcome = "max_turns"
    except (KeyboardInterrupt, asyncio.CancelledError):
        final_outcome = "interrupted"
        raise
    finally:
        summary: HeadlessRunSummary | None = None
        if effective_stop and final_outcome is not None:
            summary = _build_run_summary(
                client=active_client,
                session=headless_session,
                scenario=scenario,
                outcome=final_outcome,
                scenario_status=last_scenario_status,
                turns=turn,
                started_at=started_at,
                save_dir=cfg.save_dir,
                save_results=cfg.save_results,
                timelapse_recorder=timelapse_recorder,
            )
            _print_final_banner(summary)
        if timelapse_recorder is not None:
            timelapse_recorder.cleanup()
        if owns_client:
            active_client.close()

    return summary


def _print_scenarios_table(
    *,
    user_data_path: str | None,
    name_filter: str | None,
    source_filter: str | None,
) -> int:
    scenarios = discover_scenarios(user_data_path=user_data_path)
    if source_filter:
        sf = source_filter.strip().lower()
        scenarios = [s for s in scenarios if s.source.lower() == sf]
    if name_filter:
        nf = name_filter.strip().lower()
        scenarios = [
            s
            for s in scenarios
            if nf in s.name.lower() or nf in s.internal_name.lower() or nf in Path(s.path).name.lower()
        ]
    if not scenarios:
        print("No matching scenarios found.", file=sys.stderr)
        return 1

    print(f"Found {len(scenarios)} scenario(s):\n")
    print(f"{'Scenario Name':<44} {'Source':<8} {'Objective':<24} {'File'}")
    print("-" * 104)
    for s in scenarios:
        print(f"{s.name[:43]:<44} {s.source:<8} {s.objective_type:<24} {Path(s.path).name}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Run an autonomous OpenRCT2 agent in live GUI mode or headless scenario mode "
            "(plays a chosen scenario until win or loss)."
        )
    )
    # Headless scenario options
    headless_group = parser.add_argument_group("Headless Scenario Mode")
    headless_group.add_argument(
        "--headless",
        action="store_true",
        help="Launch an isolated headless OpenRCT2 instance and play until scenario win or loss",
    )
    headless_group.add_argument(
        "--scenario",
        default=None,
        help="Scenario name (e.g. 'Forest Frontiers', 'Crazy Castle', 'Electric Fields') or path to .sc4/.sc6/.park (implies --headless)",
    )
    headless_group.add_argument(
        "--list-scenarios",
        action="store_true",
        help="List all discovered RCT1/RCT2/custom scenarios and exit",
    )
    headless_group.add_argument(
        "--filter",
        default=None,
        help="Optional substring filter for --list-scenarios",
    )
    headless_group.add_argument(
        "--source",
        default=None,
        help="Optional game source filter for --list-scenarios (e.g. rct1, rct1aa, rct1ll, rct2, rct2ww, rct2tt)",
    )
    headless_group.add_argument(
        "--game-speed",
        type=int,
        default=None,
        choices=range(1, 9),
        metavar="1..8",
        help="OpenRCT2 speed in headless mode: 1=1x, 2=2x, 3=4x, 4=8x, 5..8=hyper (default: 8 hyper when stepped, 2 when continuous)",
    )
    headless_group.add_argument(
        "--step-days",
        type=int,
        default=None,
        help="Stepped headless cadence: pause during agent turns and advance N in-game days between turns (default: 10 in headless = ~3 turns/month; set 0 for continuous real-time)",
    )
    headless_group.add_argument(
        "--allow-early-completion",
        action="store_true",
        help="Allow winning deadline scenarios (guestsBy / parkValueBy) as soon as target is reached",
    )
    headless_group.add_argument(
        "--save-dir",
        default="runs/headless",
        help="Directory to write final .park saves and JSON run reports in headless mode (default: runs/headless)",
    )
    headless_group.add_argument(
        "--no-save",
        action="store_true",
        help="Skip exporting final .park save and JSON summary report",
    )
    headless_group.add_argument(
        "--openrct2-bin",
        default=None,
        help="Optional path to openrct2-cli or OpenRCT2 binary (auto-detected by default)",
    )
    headless_group.add_argument(
        "--plugin-bundle",
        default=None,
        help="Optional path to compiled openrct2-agent-bridge.js (auto-detected by default)",
    )
    headless_group.add_argument(
        "--keep-temp-dir",
        action="store_true",
        help="Keep the temporary headless OpenRCT2 user-data directory after exit for debugging",
    )
    headless_group.add_argument(
        "--stop-on-scenario-end",
        action="store_true",
        help="Stop automatically when scenario status becomes 'completed' or 'failed' (always enabled in --headless)",
    )
    headless_group.add_argument(
        "--timelapse",
        action="store_true",
        help="Capture OpenRCT2 overview frames throughout the headless run and compile an animated GIF",
    )
    headless_group.add_argument(
        "--timelapse-every",
        type=int,
        default=1,
        help="Capture a timelapse frame every N turns when --timelapse is enabled (default: 1)",
    )
    headless_group.add_argument(
        "--timelapse-fps",
        type=float,
        default=5.0,
        help="Output GIF framerate in frames per second when --timelapse is enabled (default: 5.0)",
    )
    headless_group.add_argument(
        "--timelapse-zoom",
        type=int,
        default=2,
        help="OpenRCT2 giant screenshot zoom level for timelapse frames (0=closest .. 3=farthest, default: 2)",
    )
    headless_group.add_argument(
        "--timelapse-width",
        type=int,
        default=1200,
        help="Maximum timelapse frame width in pixels (default: 1200)",
    )

    # Agent & Bridge options
    parser.add_argument(
        "--backend",
        choices=["auto", "agy-cli", "sdk"],
        default="auto",
        help="Backend: 'agy-cli' (uses local agy login/quota + openrct2 MCP), 'sdk' (uses GEMINI_API_KEY/Vertex), or 'auto' (default)",
    )
    parser.add_argument("--host", default=os.environ.get("OPENRCT2_BRIDGE_HOST", "127.0.0.1"))
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Bridge TCP port (default: 9876 in live mode; auto-selected preferring 9876 in headless mode)",
    )
    parser.add_argument("--user-data-path", default=os.environ.get("OPENRCT2_USER_DATA_PATH"))
    parser.add_argument(
        "--interval",
        type=float,
        default=3.0,
        help="Seconds to wait between autonomous turns in continuous play (default: 3)",
    )
    parser.add_argument(
        "--max-turns",
        type=int,
        default=None,
        help="Optional max turns before exiting (default: play continuously / until scenario win or loss)",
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

    if args.list_scenarios:
        sys.exit(
            _print_scenarios_table(
                user_data_path=args.user_data_path,
                name_filter=args.filter,
                source_filter=args.source,
            )
        )

    use_headless = bool(args.headless or args.scenario)
    effective_step_days = max(0, args.step_days) if args.step_days is not None else (10 if use_headless else 0)
    effective_game_speed = args.game_speed if args.game_speed is not None else (8 if effective_step_days > 0 else 2)
    headless_session: HeadlessOpenRCT2Session | None = None
    resolved_scenario: ScenarioInfo | None = None
    save_dir = Path(args.save_dir).expanduser() if args.save_dir else None

    if use_headless:
        if not args.scenario:
            print(
                "Error: --headless requires --scenario <name_or_path>. "
                "Run `rct-agent-play --list-scenarios` to see available scenarios.",
                file=sys.stderr,
            )
            sys.exit(1)
        try:
            resolved_scenario = resolve_scenario(args.scenario, user_data_path=args.user_data_path)
        except ScenarioResolutionError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            sys.exit(1)

        print(
            f"[rct-agent] Launching headless OpenRCT2 for '{resolved_scenario.name}' "
            f"[{resolved_scenario.source}] ({resolved_scenario.path})...",
            flush=True,
        )
        headless_session = HeadlessOpenRCT2Session(
            resolved_scenario,
            host=args.host,
            port=args.port if args.port is not None else 0,
            user_data_path=args.user_data_path,
            openrct2_bin=args.openrct2_bin,
            plugin_bundle=args.plugin_bundle,
            allow_early_completion=args.allow_early_completion,
            initial_speed=effective_game_speed,
            keep_temp_dir=args.keep_temp_dir,
        )
        try:
            headless_session.start()
        except Exception as exc:
            print(f"Error starting headless OpenRCT2: {exc}", file=sys.stderr)
            sys.exit(1)

    effective_port = args.port if args.port is not None else int(os.environ.get("OPENRCT2_BRIDGE_PORT", "9876"))

    exit_code = 0
    try:
        runner_cfg = RunnerConfig(
            backend=args.backend,
            host=args.host,
            port=effective_port,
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
            stop_on_scenario_end=args.stop_on_scenario_end or use_headless,
            step_days=effective_step_days,
            game_speed=effective_game_speed,
            save_dir=save_dir,
            save_results=not args.no_save,
            timelapse=args.timelapse,
            timelapse_every=args.timelapse_every,
            timelapse_fps=args.timelapse_fps,
            timelapse_zoom=args.timelapse_zoom,
            timelapse_width=args.timelapse_width,
            keep_timelapse_frames=args.keep_temp_dir,
        )
        summary = asyncio.run(
            run_realtime_loop(
                config=runner_cfg,
                headless_session=headless_session,
                scenario=resolved_scenario,
            )
        )
        if summary is not None:
            if summary.outcome == "won":
                exit_code = 0
            elif summary.outcome == "lost":
                exit_code = 2
            else:
                exit_code = 1
    except KeyboardInterrupt:
        print("\n[rct-agent] Stopped.")
        exit_code = 130
    finally:
        if headless_session is not None:
            headless_session.stop()

    if exit_code != 0:
        sys.exit(exit_code)


if __name__ == "__main__":
    main()

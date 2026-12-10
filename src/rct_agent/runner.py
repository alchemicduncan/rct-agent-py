from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import shutil
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from .agy import (
    DEFAULT_SYSTEM_INSTRUCTIONS,
    AgentTurnReport,
    build_agy_tools,
    build_mcp_server_config,
)
from .client import OpenRCT2Client, OpenRCT2RpcError
from .models import GameDateInfo, HeadlessRunSummary
from .scenarios import (
    HeadlessOpenRCT2Session,
    ScenarioInfo,
    ScenarioResolutionError,
    discover_scenarios,
    resolve_scenario,
    slugify,
)
from .timelapse import TimelapseRecorder, render_park_screenshot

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


def _collect_turn_snapshot(
    client: OpenRCT2Client,
    *,
    include_map_overview: bool = False,
) -> str | None:
    """Pre-fetch a compact live park snapshot over local TCP (~20ms) to skip 6-8 read-only LLM round-trips."""
    try:
        park = client.call_raw("get_park_summary", timeout=3.0)
    except Exception:
        return None

    obj = park.get("objective_progress") or {}
    snapshot: dict[str, Any] = {
        "date": _format_date(park.get("date")),
        "scenario": park.get("scenario_name"),
        "status": park.get("scenario_status"),
        "park_rating": park.get("park_rating"),
        "rating_health": obj.get("park_rating_health"),
        "warning_days": obj.get("park_rating_warning_days", 0),
        "guests": park.get("guests"),
        "soft_cap": park.get("suggested_guest_maximum"),
        "cash": park.get("cash"),
        "loan": park.get("bank_loan"),
        "max_loan": park.get("max_bank_loan"),
        "no_money": park.get("no_money"),
        "free_entry": park.get("free_park_entry"),
        "park_value": park.get("park_value"),
        "weather": (park.get("weather") or {}).get("current"),
        "objective": {
            "type": obj.get("objective_type"),
            "summary": obj.get("summary"),
            "pct": obj.get("percent_complete"),
            "months_left": obj.get("months_remaining"),
            "urgency": obj.get("urgency"),
            "soft_cap_gap": obj.get("soft_cap_gap"),
            "recommended": (obj.get("recommended_actions") or [])[:4],
        },
    }

    if include_map_overview:
        try:
            ov = client.call_raw("get_map_overview", timeout=3.0)
            map_info: dict[str, Any] = {
                "size": ov.get("map_size") or {"width": ov.get("width"), "height": ov.get("height")},
                "entrances": ov.get("park_entrances"),
                "owned_bounds": ov.get("owned_bounds"),
            }
            if ov.get("land_for_sale"):
                map_info["land_price"] = ov.get("land_price")
                map_info["land_for_sale"] = ov.get("land_for_sale")
            if ov.get("construction_rights_for_sale"):
                map_info["construction_rights_price"] = ov.get("construction_rights_price")
                map_info["construction_rights_for_sale"] = ov.get("construction_rights_for_sale")
            snapshot["map"] = map_info
        except Exception:
            pass

    try:
        gs = client.call_raw("get_guest_summary", timeout=3.0)
        thoughts = [{"thought": t.get("thought"), "count": t.get("count")} for t in (gs.get("top_thoughts") or [])[:8]]
        snapshot["guests_detail"] = {
            "avg_happiness": gs.get("average_happiness"),
            "lost": gs.get("lost_count"),
            "hungry": gs.get("hungry_count"),
            "thirsty": gs.get("thirsty_count"),
            "toilet": gs.get("toilet_count"),
            "nauseous": gs.get("nauseous_count"),
            "top_thoughts": thoughts,
        }
    except Exception:
        pass

    try:
        staff_res = client.call_raw("list_staff", timeout=3.0)
        counts: dict[str, int] = {}
        for s in staff_res.get("staff") or []:
            st = str(s.get("staff_type", "other"))
            counts[st] = counts.get(st, 0) + 1
        snapshot["staff"] = counts
    except Exception:
        pass

    try:
        rides_res = client.call_raw("list_rides", timeout=3.0)
        raw_rides = rides_res.get("rides") or []
        ride_mix: dict[str, int] = {
            "rollercoaster": 0,
            "gentle": 0,
            "thrill": 0,
            "water": 0,
            "transport": 0,
            "shop": 0,
        }
        built_types: set[int] = set()
        compact_rides: list[dict[str, Any]] = []
        for r in raw_rides:
            cat = str(r.get("category") or r.get("classification") or "other")
            if cat in ride_mix:
                ride_mix[cat] += 1
            elif r.get("classification") in ("stall", "facility"):
                ride_mix["shop"] += 1
            if isinstance(r.get("type"), int):
                built_types.add(r["type"])
        for r in raw_rides[:40]:
            entry: dict[str, Any] = {
                "id": r.get("id"),
                "name": r.get("name"),
                "cat": r.get("category") or r.get("classification"),
                "status": r.get("status"),
                "cust": r.get("total_customers"),
            }
            if r.get("excitement", -1) >= 0:
                entry["exc"] = r.get("excitement")
                entry["int"] = r.get("intensity")
            if r.get("breakdown_reason") and r.get("breakdown_reason") != "none":
                entry["broken"] = r.get("breakdown_reason")
            compact_rides.append(entry)
        snapshot["rides_count"] = len(raw_rides)
        snapshot["ride_mix"] = ride_mix
        snapshot["rides"] = compact_rides

        # Surface researched categories & smaller specialty tracked rides not yet built!
        try:
            avail_res = client.call_raw("list_available_rides", {"invented_only": True}, timeout=3.0)
            avail_rides = avail_res.get("rides") or []
            avail_cats: set[str] = set()
            unbuilt_specialty: list[str] = []
            # Specialty tracked/transport/water ride types worth highlighting for park variety
            specialty_type_ids = {
                5,
                6,
                7,
                14,
                18,
                20,
                21,
                22,
                23,
                24,
                25,
                26,
                27,
                37,
                43,
                63,
                64,
                71,
                72,
            }
            seen_spec: set[int] = set()
            for ar in avail_rides:
                ar_cat = str(ar.get("category") or "")
                if ar_cat in ("transport", "water", "thrill", "gentle", "rollercoaster"):
                    avail_cats.add(ar_cat)
                rt = ar.get("primary_ride_type")
                if isinstance(rt, int) and rt in specialty_type_ids and rt not in built_types and rt not in seen_spec:
                    seen_spec.add(rt)
                    unbuilt_specialty.append(f"{ar.get('name')} ({ar_cat}, type={rt})")
            missing_cats = sorted(
                c
                for c in ("transport", "water", "thrill", "gentle", "rollercoaster")
                if c in avail_cats and ride_mix.get(c, 0) == 0
            )
            if missing_cats:
                snapshot["missing_categories"] = missing_cats
            if unbuilt_specialty:
                snapshot["unbuilt_specialty_rides"] = unbuilt_specialty[:8]
        except Exception:
            pass
    except Exception:
        pass

    try:
        hyg = client.call_raw("audit_park_hygiene", timeout=3.0)
        undec = hyg.get("undecorated_rides") or []
        unhoused = hyg.get("unhoused_stations") or []
        snapshot["hygiene"] = {
            "scenery_tiles": hyg.get("scenery_tile_count", 0),
            "wall_tiles": hyg.get("wall_tile_count", 0),
            "stranded_paths": len(hyg.get("stranded_path_tiles") or []),
            "orphan_queues": len(hyg.get("orphan_queue_tiles") or []),
            "dead_ends": len(hyg.get("dead_end_stubs") or []),
            "double_wide": len(hyg.get("double_wide_path_tiles") or []),
            "trapping_banners": len(hyg.get("trapping_banners") or []),
            "unconnected_rides": (hyg.get("unconnected_rides") or [])[:10],
            "closed_empty_rides": (hyg.get("closed_empty_rides") or [])[:10],
            "undecorated_rides": undec[:6],
            "unhoused_stations": unhoused[:6],
        }
    except Exception:
        pass

    return json.dumps(snapshot, separators=(",", ":"))


def _build_turn_prompt(
    turn: int,
    bridge_mode: str,
    is_first_agy_turn: bool = False,
    handoff_note: str | None = None,
    *,
    headless: bool = False,
    scenario_name: str | None = None,
    step_days: int = 0,
    live_snapshot: str | None = None,
) -> str:
    prefix = ""
    if is_first_agy_turn:
        prefix = f"{DEFAULT_SYSTEM_INSTRUCTIONS}\n\n"
    if headless:
        sc_label = f" '{scenario_name}'" if scenario_name else ""
        if step_days > 0:
            prefix += (
                f"STEPPED HEADLESS SCENARIO MODE{sc_label}: Running headless (no GUI/viewport — NEVER call "
                "`capture_view` or `move_camera`). The game is PAUSED during your turn (building while paused is "
                f"enabled) and automatically advances {step_days} in-game days at hyper speed after your turn "
                "(or 3 days if Park Rating < 750), stopping immediately on WIN (`completed`) or LOSS (`failed`). "
                "Do NOT call `set_paused`, `set_speed`, or `step_simulation` — execute 4-6 crisp, high-impact "
                "improvements per turn while keeping Park Rating 800–999 and ensuring every opened ride is "
                "reachable from the park entrance.\n\n"
            )
        else:
            prefix += (
                f"HEADLESS SCENARIO MODE{sc_label}: Running headless (no GUI/viewport — NEVER call `capture_view` "
                "or `move_camera`). This session ends automatically as soon as the scenario is WON (`completed`) "
                "or LOST (`failed`). Focus relentlessly on winning the scenario objective while keeping Park Rating "
                "high (800–999) and ensuring every opened ride is reachable from the park entrance. Time control is "
                "enabled: use `set_speed(1)` while building or rescuing rating, and `set_speed(2)` or `3` only when "
                "your park is healthy and stable.\n\n"
            )
    if handoff_note:
        prefix += f"Previous session handoff summary: {handoff_note}\n\n"
    if live_snapshot:
        prefix += (
            "LIVE PARK SNAPSHOT (pre-fetched right before this turn — DO NOT waste round-trips re-calling "
            "`get_park_summary`, `get_objective_progress`, `get_guest_summary`, `list_rides`, `list_staff`, "
            "or `audit_park_hygiene` unless verifying after your edits):\n"
            f"{live_snapshot}\n\n"
        )

    if bridge_mode == "observe_only":
        return (
            f"{prefix}Turn {turn} (Observe Only mode): Review the live park state and report your recommended "
            "next action without modifying anything."
        )
    if turn == 1 or handoff_note:
        if live_snapshot:
            return (
                f"{prefix}Turn {turn}: Using the pre-fetched snapshot above, inspect `list_available_rides` "
                "and `list_scenery_groups`, apply the relevant `rct-*` skill best practices, and immediately "
                "execute 4-6 concrete, budget-safe improvements advancing the scenario objective while keeping "
                "Park Rating >= 800 and theming rides/plazas to match the scenario biome!"
            )
        return (
            f"{prefix}Turn {turn}: Inspect the live park in parallel (`get_park_summary`, `get_objective_progress`, "
            "`get_map_overview`, `list_rides`, `list_available_rides`, `list_scenery_groups`, `list_staff`, "
            "`get_guest_summary`). Load `rct-scenario-objectives` plus other relevant `rct-*` workspace skills "
            "before building or tuning, and execute 4-6 concrete, budget-safe improvements directly "
            "advancing the scenario objective."
        )
    if live_snapshot:
        return (
            f"{prefix}Turn {turn}: Using the pre-fetched snapshot above: "
            "(1) Keep Park Rating high (800–999 — if < 750 or warning_days > 0, fix rating causes FIRST!). "
            "(2) If `unconnected_rides` or `closed_empty_rides` (including any ride stuck in `testing`) is non-empty, "
            "FINISH connecting and opening them via `connect_footpath` — or demolish them if boxed in — BEFORE building new rides! "
            "(3) Execute 4-6 concrete, budget-safe improvements advancing the scenario objective: balance `ride_mix` by "
            "weaving in `missing_categories` and `unbuilt_specialty_rides` (Transport rides like Miniature Railway/Monorail/Chairlift, "
            "Water rides, and custom smaller tracked rides like Go-Karts/Mini Golf/Car Ride/Observation Tower/Maze via `rct-specialty-rides`!) "
            "alongside custom coasters. "
            "(4) Whenever `undecorated_rides` or `unhoused_stations` is non-empty (or `wall_tiles` is low — within budget, "
            "or freely in `no_money` parks), include 1-2 theming & showcase park architecture actions: enclosed station depots "
            "rides start inside (`build_station_building`), pass-through show buildings / mine sheds / castle gatehouses / "
            "indoor flat-ride halls (`build_ride_building`), full ringed **Food Courts** (`build_food_court`), landscaped "
            "**Formal/Oasis Gardens** (`build_garden_plaza`), zone entrance gateways / landmark buildings / courtyard enclosures "
            "(`build_themed_structure`), and biome-matched landscaping (`decorate_ride`, `place_scenery_batch`, `paint_surface`) "
            "— never leaving abrupt unframed terrain patches! If buildable owned space gets tight and `land_for_sale` or "
            "`construction_rights_for_sale` is available (check `get_map_overview`), expand using `buy_land` or "
            "`buy_construction_rights`!"
        )
    return (
        f"{prefix}Turn {turn}: Check updated park state in parallel (`get_park_summary`, `get_objective_progress`, "
        "`get_guest_summary`, `list_rides`, `list_staff`, `get_events`, and periodically `audit_park_hygiene`). "
        "Keep Park Rating high (800–999 — if < 750, fix rating causes FIRST!) and execute 4-6 concrete, "
        "budget-safe improvements that actively advance the scenario objective before the deadline "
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


def classify_scenario_outcome(
    scenario_status: str | None,
) -> Literal["won", "lost"] | None:
    if scenario_status == "completed":
        return "won"
    if scenario_status == "failed":
        return "lost"
    return None


def _format_money(tenths: int | None) -> str:
    if tenths is None:
        return "?"
    return f"${tenths / 10:,.2f}"


def _format_date(date_info: GameDateInfo | dict[str, Any] | None) -> str:
    if date_info is None:
        return "?"
    if isinstance(date_info, GameDateInfo):
        year, month, day = date_info.year, date_info.month, date_info.day
    else:
        year = date_info.get("year", "?")
        month = date_info.get("month", "?")
        day = date_info.get("day", "?")
    month_names = ["Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct"]
    m_str = month_names[month] if isinstance(month, int) and 0 <= month < len(month_names) else str(month)
    return f"Year {year}, {m_str} {day}"


def _format_timelapse_label(
    scenario_name: str,
    turn: int,
    park_data: dict[str, Any] | None,
    *,
    suffix: str = "",
) -> str:
    data = park_data or {}
    date_str = _format_date(data.get("date"))
    guests = data.get("guests")
    rating = data.get("park_rating")
    rides = data.get("num_rides")
    turn_label = "Start" if turn == 0 else f"Turn {turn}"
    parts = [scenario_name, turn_label, date_str]
    if guests is not None:
        parts.append(f"Guests: {guests}")
    if rating is not None:
        parts.append(f"Rating: {rating}")
    if rides is not None:
        parts.append(f"Rides: {rides}")
    if suffix:
        parts.append(suffix)
    return "  |  ".join(parts)


def _build_run_summary(
    *,
    client: OpenRCT2Client,
    session: HeadlessOpenRCT2Session | None,
    scenario: ScenarioInfo | None,
    outcome: Literal["won", "lost", "max_turns", "interrupted", "process_exited"],
    scenario_status: str,
    turns: int,
    started_at: float,
    save_dir: Path | None,
    save_results: bool,
    timelapse_recorder: TimelapseRecorder | None = None,
) -> HeadlessRunSummary:
    elapsed = round(time.monotonic() - started_at, 2)
    park_data: dict[str, Any] = {}
    if session is None or session.is_alive():
        try:
            park_data = client.call_raw("get_park_summary", timeout=5.0)
        except Exception:
            park_data = {}

    sc_name = park_data.get("scenario_name") or (scenario.name if scenario else "Unknown Scenario")
    sc_path = scenario.path if scenario else ""
    obj_prog = park_data.get("objective_progress") or {}
    obj_type = obj_prog.get("objective_type") or (park_data.get("objective") or {}).get("type", "")
    obj_summary = obj_prog.get("summary", "")
    final_date = GameDateInfo.model_validate(park_data["date"]) if isinstance(park_data.get("date"), dict) else None

    save_path_str: str | None = None
    screenshot_path_str: str | None = None
    timelapse_gif_path_str: str | None = None
    report_path_str: str | None = None
    if save_results and save_dir is not None:
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        stem = f"{stamp}-{slugify(sc_name)[:36]}-{outcome}"
        if session is not None and session.is_alive():
            exported = session.export_save(client, save_dir, stem)
            if exported is not None:
                save_path_str = str(exported)
                rendered = render_park_screenshot(exported, save_dir / f"{stem}-overview.png")
                if rendered is not None:
                    screenshot_path_str = str(rendered)
                if timelapse_recorder is not None:
                    final_suffix = "WON!" if outcome == "won" else outcome.upper()
                    final_label = _format_timelapse_label(sc_name, turns, park_data, suffix=final_suffix)
                    timelapse_recorder.capture_from_park_file(exported, label=final_label)
                    gif_path = timelapse_recorder.compile_gif(save_dir / f"{stem}-timelapse.gif")
                    if gif_path is not None:
                        timelapse_gif_path_str = str(gif_path)

        summary = HeadlessRunSummary(
            scenario_name=sc_name,
            scenario_path=sc_path,
            outcome=outcome,
            scenario_status=park_data.get("scenario_status") or scenario_status,
            objective_type=obj_type,
            objective_summary=obj_summary,
            turns=turns,
            elapsed_seconds=elapsed,
            final_date=final_date,
            park_rating=park_data.get("park_rating"),
            guests=park_data.get("guests"),
            cash=park_data.get("cash"),
            bank_loan=park_data.get("bank_loan"),
            park_value=park_data.get("park_value"),
            company_value=park_data.get("company_value"),
            num_rides=park_data.get("num_rides"),
            save_path=save_path_str,
            screenshot_path=screenshot_path_str,
            timelapse_gif_path=timelapse_gif_path_str,
        )
        save_dir.mkdir(parents=True, exist_ok=True)
        report_path = save_dir / f"{stem}.json"
        summary.report_path = str(report_path)
        report_path.write_text(summary.model_dump_json(indent=2) + "\n", encoding="utf-8")
        return summary

    return HeadlessRunSummary(
        scenario_name=sc_name,
        scenario_path=sc_path,
        outcome=outcome,
        scenario_status=park_data.get("scenario_status") or scenario_status,
        objective_type=obj_type,
        objective_summary=obj_summary,
        turns=turns,
        elapsed_seconds=elapsed,
        final_date=final_date,
        park_rating=park_data.get("park_rating"),
        guests=park_data.get("guests"),
        cash=park_data.get("cash"),
        bank_loan=park_data.get("bank_loan"),
        park_value=park_data.get("park_value"),
        company_value=park_data.get("company_value"),
        num_rides=park_data.get("num_rides"),
        save_path=save_path_str,
        report_path=report_path_str,
    )


def _print_final_banner(summary: HeadlessRunSummary) -> None:
    title_map = {
        "won": "SCENARIO WON!",
        "lost": "SCENARIO FAILED!",
        "max_turns": "STOPPED (MAX TURNS REACHED)",
        "interrupted": "STOPPED (INTERRUPTED)",
        "process_exited": "STOPPED (OPENRCT2 PROCESS EXITED)",
    }
    banner = title_map.get(summary.outcome, summary.outcome.upper())
    print("\n" + "=" * 68, flush=True)
    print(f"[rct-agent] {banner} — {summary.scenario_name}", flush=True)
    print("=" * 68, flush=True)
    if summary.objective_summary:
        print(f"  Objective    : {summary.objective_summary}", flush=True)
    print(f"  Outcome      : {summary.outcome} (status={summary.scenario_status})", flush=True)
    print(f"  Final Date   : {_format_date(summary.final_date)}", flush=True)
    print(
        f"  Turns / Time : {summary.turns} turns in {summary.elapsed_seconds:.1f}s",
        flush=True,
    )
    print(
        f"  Park Stats   : Rating={summary.park_rating} | Guests={summary.guests} | "
        f"Rides={summary.num_rides} | Cash={_format_money(summary.cash)} | "
        f"Loan={_format_money(summary.bank_loan)}",
        flush=True,
    )
    print(
        f"  Valuation    : Park Value={_format_money(summary.park_value)} | "
        f"Company Value={_format_money(summary.company_value)}",
        flush=True,
    )
    if summary.save_path:
        print(f"  Saved Park   : {summary.save_path}", flush=True)
    if summary.screenshot_path:
        print(f"  Overview PNG : {summary.screenshot_path}", flush=True)
    if summary.timelapse_gif_path:
        print(f"  Timelapse GIF: {summary.timelapse_gif_path}", flush=True)
    if summary.report_path:
        print(f"  JSON Report  : {summary.report_path}", flush=True)
    print("=" * 68 + "\n", flush=True)


async def _wait_between_turns(
    *,
    client: OpenRCT2Client,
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
                180.0,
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
) -> HeadlessRunSummary | None:
    _load_dotenv_if_present()
    chosen = _resolve_backend(backend, vertex)
    is_headless = headless_session is not None
    effective_stop = stop_on_scenario_end or is_headless
    effective_port = headless_session.port if headless_session is not None else port
    effective_user_data = (
        str(headless_session.temp_dir)
        if headless_session is not None and headless_session.temp_dir is not None
        else user_data_path
    )

    mode_label = f"headless ({scenario.name})" if is_headless and scenario else "live"
    cadence_label = (
        f"step={step_days}d @ speed={game_speed}"
        if step_days > 0
        else f"continuous @ speed={game_speed}, interval={interval_seconds}s"
    )
    print(
        f"[rct-agent] Mode: {mode_label} ({cadence_label}) | Backend: {chosen} | Bridge: {host}:{effective_port}",
        flush=True,
    )
    if is_headless and chosen == "agy-cli" and effective_port != 9876:
        print(
            f"[rct-agent] Note: default port 9876 was busy, so headless OpenRCT2 bound to {effective_port}. "
            "If `agy` reuses a background MCP server on 9876, stop the GUI OpenRCT2 or pass --backend sdk.",
            flush=True,
        )

    client = OpenRCT2Client(host=host, port=effective_port, user_data_path=effective_user_data)
    started_at = time.monotonic()
    turn = 0
    final_outcome: Literal["won", "lost", "max_turns", "interrupted", "process_exited"] | None = None
    last_scenario_status = "inProgress"
    scenario_name = scenario.name if scenario else None
    timelapse_recorder: TimelapseRecorder | None = None
    safe_timelapse_every = max(1, timelapse_every)
    if timelapse and is_headless and save_results:
        frames_dir = (
            (headless_session.temp_dir / "timelapse_frames")
            if headless_session is not None and headless_session.temp_dir is not None
            else None
        )
        timelapse_recorder = TimelapseRecorder(
            frames_dir=frames_dir,
            zoom=timelapse_zoom,
            max_width=timelapse_width,
            fps=timelapse_fps,
            keep_frames=keep_timelapse_frames,
        )
        print(
            f"[rct-agent] Timelapse recording enabled (every {safe_timelapse_every} turn(s), "
            f"zoom={timelapse_zoom}, {timelapse_fps:.1f} fps, width<={timelapse_width}px)",
            flush=True,
        )

    def _capture_timelapse_snapshot(frame_turn: int, park_data: dict[str, Any] | None = None) -> None:
        if timelapse_recorder is None or headless_session is None or not headless_session.is_alive():
            return
        data = park_data
        if data is None:
            try:
                data = client.call_raw("get_park_summary", timeout=4.0)
            except Exception:
                data = {}
        label = _format_timelapse_label(scenario_name or "OpenRCT2 Park", frame_turn, data)
        captured = timelapse_recorder.capture_live(client, headless_session, label=label)
        if captured is not None:
            print(
                f"[rct-agent] Captured timelapse frame #{len(timelapse_recorder.frame_paths)} ({label})",
                flush=True,
            )

    if is_headless:
        try:
            init_park = client.call_raw("get_park_summary", timeout=5.0)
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
        if step_days > 0:
            with contextlib.suppress(Exception):
                client.call_raw("set_paused", {"paused": True, "allow_build_while_paused": True}, timeout=3.0)

    if is_headless and step_days > 0:
        await _prepare_stepped_turn()

    try:
        if chosen == "agy-cli":
            schema_json = json.dumps(AgentTurnReport.model_json_schema(), separators=(",", ":"))
            active_conv_id = conversation_id
            turns_in_conv = 0
            last_handoff: str | None = None

            while max_turns is None or turn < max_turns:
                if headless_session is not None and not headless_session.is_alive():
                    final_outcome = "process_exited"
                    break

                try:
                    status = client.call_raw("get_game_status")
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

                if rotate_every > 0 and turns_in_conv >= rotate_every:
                    print(
                        f"[rct-agent] Rotating agy conversation after {turns_in_conv} turns to keep latency fast.",
                        flush=True,
                    )
                    active_conv_id = None
                    turns_in_conv = 0

                turn += 1
                is_fresh = active_conv_id is None
                live_snapshot = _collect_turn_snapshot(client, include_map_overview=(turn == 1 or is_fresh))
                prompt = _build_turn_prompt(
                    turn,
                    bridge_mode,
                    is_first_agy_turn=is_fresh,
                    handoff_note=last_handoff if is_fresh else None,
                    headless=is_headless,
                    scenario_name=scenario_name,
                    step_days=step_days,
                    live_snapshot=live_snapshot,
                )
                print(
                    f"\n[rct-agent] === Turn {turn} (agy-cli, bridge={bridge_mode}, "
                    f"date={_format_date(status.get('date'))}, status={last_scenario_status}) ===",
                    flush=True,
                )
                turn_t0 = time.monotonic()
                cli_res, report = await _run_agy_cli_turn(
                    prompt=prompt,
                    conversation_id=active_conv_id,
                    model=model,
                    effort=effort,
                    schema_json=schema_json,
                    port=effective_port,
                    host=host,
                    user_data_path=effective_user_data,
                )
                turn_elapsed = time.monotonic() - turn_t0
                if cli_res.conversation_id:
                    active_conv_id = cli_res.conversation_id
                turns_in_conv += 1

                dur = f"{turn_elapsed:.1f}s"
                if report:
                    last_handoff = (
                        f"Rating={report.park_rating}, Cash={report.cash}, Guests={report.guests}. "
                        f"Recent: {'; '.join(report.actions_taken[-2:])}. Next priority: {report.next_priority}"
                    )
                    print(f"[rct-agent] Turn {turn} done in {dur} (conv={active_conv_id}):", flush=True)
                    print(report.model_dump_json(indent=2), flush=True)
                else:
                    print(f"[rct-agent] Turn {turn} done in {dur}: {cli_res.response}", flush=True)

                # Re-check win/loss immediately after the agent's actions
                rescue_mode = False
                if effective_stop:
                    try:
                        post_status = client.call_raw("get_game_status", timeout=3.0)
                        last_scenario_status = post_status.get("scenario_status", last_scenario_status)
                        warn_days = post_status.get("park_rating_warning_days") or 0
                        if warn_days > 0 or (report is not None and 0 < report.park_rating < 750):
                            rescue_mode = True
                        terminal = classify_scenario_outcome(last_scenario_status)
                        if terminal is not None:
                            final_outcome = terminal
                            break
                    except (ConnectionError, OSError, OpenRCT2RpcError):
                        if headless_session is not None and not headless_session.is_alive():
                            final_outcome = "process_exited"
                            break

                if max_turns is None or turn < max_turns:
                    wait_outcome, last_scenario_status = await _wait_between_turns(
                        client=client,
                        session=headless_session,
                        interval_seconds=interval_seconds,
                        step_days=step_days,
                        game_speed=game_speed,
                        stop_on_scenario_end=effective_stop,
                        rescue_mode=rescue_mode,
                    )
                    if wait_outcome is not None:
                        final_outcome = wait_outcome
                        break
                    if turn % safe_timelapse_every == 0:
                        _capture_timelapse_snapshot(turn)
            else:
                if max_turns is not None:
                    final_outcome = "max_turns"
        else:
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
                port=effective_port,
                user_data_path=effective_user_data,
                tool_mode=tool_mode,
                vertex=vertex,
                project=project,
                location=location,
                model=model,
                api_key=api_key,
                skills_dir=skills_dir,
            )

            async with Agent(config) as agent:
                while max_turns is None or turn < max_turns:
                    if headless_session is not None and not headless_session.is_alive():
                        final_outcome = "process_exited"
                        break

                    try:
                        status = client.call_raw("get_game_status")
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
                    live_snapshot = _collect_turn_snapshot(client, include_map_overview=(turn == 1))
                    prompt = _build_turn_prompt(
                        turn,
                        bridge_mode,
                        headless=is_headless,
                        scenario_name=scenario_name,
                        step_days=step_days,
                        live_snapshot=live_snapshot,
                    )
                    print(
                        f"\n[rct-agent] === Turn {turn} (sdk, bridge={bridge_mode}, "
                        f"date={_format_date(status.get('date'))}, status={last_scenario_status}) ===",
                        flush=True,
                    )
                    turn_t0 = time.monotonic()
                    response = await agent.chat(prompt)
                    turn_elapsed = time.monotonic() - turn_t0
                    raw_report = await response.structured_output()
                    report: AgentTurnReport | None = None
                    if raw_report:
                        report = AgentTurnReport.model_validate(raw_report)
                        print(f"[rct-agent] Turn {turn} done in {turn_elapsed:.1f}s:", flush=True)
                        print(report.model_dump_json(indent=2), flush=True)
                    else:
                        print(
                            f"[rct-agent] Turn {turn} done in {turn_elapsed:.1f}s: {await response.text()}", flush=True
                        )

                    rescue_mode = False
                    if effective_stop:
                        try:
                            post_status = client.call_raw("get_game_status", timeout=3.0)
                            last_scenario_status = post_status.get("scenario_status", last_scenario_status)
                            warn_days = post_status.get("park_rating_warning_days") or 0
                            if warn_days > 0 or (report is not None and 0 < report.park_rating < 750):
                                rescue_mode = True
                            terminal = classify_scenario_outcome(last_scenario_status)
                            if terminal is not None:
                                final_outcome = terminal
                                break
                        except (ConnectionError, OSError, OpenRCT2RpcError):
                            if headless_session is not None and not headless_session.is_alive():
                                final_outcome = "process_exited"
                                break

                    if max_turns is None or turn < max_turns:
                        wait_outcome, last_scenario_status = await _wait_between_turns(
                            client=client,
                            session=headless_session,
                            interval_seconds=interval_seconds,
                            step_days=step_days,
                            game_speed=game_speed,
                            stop_on_scenario_end=effective_stop,
                            rescue_mode=rescue_mode,
                        )
                        if wait_outcome is not None:
                            final_outcome = wait_outcome
                            break
                        if turn % safe_timelapse_every == 0:
                            _capture_timelapse_snapshot(turn)
                else:
                    if max_turns is not None:
                        final_outcome = "max_turns"
    except (KeyboardInterrupt, asyncio.CancelledError):
        final_outcome = "interrupted"
        raise
    finally:
        summary: HeadlessRunSummary | None = None
        if effective_stop and final_outcome is not None:
            summary = _build_run_summary(
                client=client,
                session=headless_session,
                scenario=scenario,
                outcome=final_outcome,
                scenario_status=last_scenario_status,
                turns=turn,
                started_at=started_at,
                save_dir=save_dir,
                save_results=save_results,
                timelapse_recorder=timelapse_recorder,
            )
            _print_final_banner(summary)
        if timelapse_recorder is not None:
            timelapse_recorder.cleanup()
        client.close()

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
        summary = asyncio.run(
            run_realtime_loop(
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
                headless_session=headless_session,
                scenario=resolved_scenario,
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

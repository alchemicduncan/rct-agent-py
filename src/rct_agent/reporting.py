from __future__ import annotations

import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from .models import GameDateInfo, HeadlessRunSummary
from .scenarios import HeadlessOpenRCT2Session, ScenarioInfo, slugify
from .timelapse import RawRpcClient, TimelapseRecorder, render_park_screenshot

RunOutcome = Literal["won", "lost", "max_turns", "interrupted", "process_exited"]


def classify_scenario_outcome(
    scenario_status: str | None,
) -> Literal["won", "lost"] | None:
    if scenario_status == "completed":
        return "won"
    if scenario_status == "failed":
        return "lost"
    return None


def format_money(tenths: int | None) -> str:
    if tenths is None:
        return "?"
    return f"${tenths / 10:,.2f}"


def format_date(date_info: GameDateInfo | dict[str, Any] | None) -> str:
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


def format_timelapse_label(
    scenario_name: str,
    turn: int,
    park_data: dict[str, Any] | None,
    *,
    suffix: str = "",
) -> str:
    data = park_data or {}
    date_str = format_date(data.get("date"))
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


def build_run_summary(
    *,
    client: RawRpcClient,
    session: HeadlessOpenRCT2Session | None,
    scenario: ScenarioInfo | None,
    outcome: RunOutcome,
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
                    final_label = format_timelapse_label(sc_name, turns, park_data, suffix=final_suffix)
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


def print_final_banner(summary: HeadlessRunSummary) -> None:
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
    print(f"  Final Date   : {format_date(summary.final_date)}", flush=True)
    print(
        f"  Turns / Time : {summary.turns} turns in {summary.elapsed_seconds:.1f}s",
        flush=True,
    )
    print(
        f"  Park Stats   : Rating={summary.park_rating} | Guests={summary.guests} | "
        f"Rides={summary.num_rides} | Cash={format_money(summary.cash)} | "
        f"Loan={format_money(summary.bank_loan)}",
        flush=True,
    )
    print(
        f"  Valuation    : Park Value={format_money(summary.park_value)} | "
        f"Company Value={format_money(summary.company_value)}",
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

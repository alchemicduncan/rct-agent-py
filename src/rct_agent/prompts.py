from __future__ import annotations

import json
from typing import Any

from .agy import DEFAULT_SYSTEM_INSTRUCTIONS
from .reporting import RawRpcClient, format_date

SPECIALTY_RIDE_TYPE_IDS: frozenset[int] = frozenset(
    {5, 6, 7, 14, 18, 20, 21, 22, 23, 24, 25, 26, 27, 37, 43, 63, 64, 71, 72}
)


def collect_turn_snapshot(
    client: RawRpcClient,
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
        "date": format_date(park.get("date")),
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

        try:
            avail_res = client.call_raw("list_available_rides", {"invented_only": True}, timeout=3.0)
            avail_rides = avail_res.get("rides") or []
            avail_cats: set[str] = set()
            unbuilt_specialty: list[str] = []
            seen_spec: set[int] = set()
            for ar in avail_rides:
                ar_cat = str(ar.get("category") or "")
                if ar_cat in ("transport", "water", "thrill", "gentle", "rollercoaster"):
                    avail_cats.add(ar_cat)
                rt = ar.get("primary_ride_type")
                if (
                    isinstance(rt, int)
                    and rt in SPECIALTY_RIDE_TYPE_IDS
                    and rt not in built_types
                    and rt not in seen_spec
                ):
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


def build_turn_prompt(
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

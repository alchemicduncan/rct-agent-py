from __future__ import annotations

import asyncio
import json
import struct
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from rct_agent.models import HeadlessRunSummary
from rct_agent.runner import (
    AgyCliTurnResult,
    _collect_turn_snapshot,
    classify_scenario_outcome,
    run_realtime_loop,
)
from rct_agent.scenarios import (
    SIDX_MAGIC,
    HeadlessOpenRCT2Session,
    ScenarioInfo,
    ScenarioResolutionError,
    discover_scenarios,
    parse_scenarios_idx,
    render_park_screenshot,
    resolve_scenario,
)


def _pack_be_str(text: str) -> bytes:
    raw = text.encode("utf-8")
    return struct.pack(">H", len(raw)) + raw


def _build_synthetic_sidx(entries: list[dict[str, Any]]) -> bytes:
    # 48-byte FileIndexHeader (matches 64-bit arm64/x86_64 OpenRCT2 alignment)
    header = bytearray(48)
    struct.pack_into("<IIBBH", header, 0, 48, SIDX_MAGIC, 4, 9, 9)
    struct.pack_into("<I", header, 40, len(entries))

    body = bytearray()
    for e in entries:
        body.extend(_pack_be_str(e["path"]))
        body.extend(
            struct.pack(
                ">QBBhHBBqH",
                e.get("timestamp", 123456),
                e.get("category", 0),
                e.get("source", 0),
                e.get("source_index", 0),
                e.get("scenario_id", 0),
                e.get("objective_type", 1),
                e.get("arg1", 1),
                e.get("arg2", 0),
                e.get("arg3", 250),
            )
        )
        body.extend(_pack_be_str(e.get("internal_name", e["name"])))
        body.extend(_pack_be_str(e["name"]))
        body.extend(_pack_be_str(e.get("details", "")))
    return bytes(header) + bytes(body)


def test_parse_scenarios_idx_roundtrip(tmp_path: Path) -> None:
    sc1 = tmp_path / "sc0.sc4"
    sc2 = tmp_path / "Crazy Castle.SC6"
    sc1.write_bytes(b"dummy")
    sc2.write_bytes(b"dummy")

    idx_file = tmp_path / "scenarios.idx"
    idx_file.write_bytes(
        _build_synthetic_sidx(
            [
                {
                    "path": str(sc1),
                    "category": 0,
                    "source": 0,
                    "objective_type": 1,
                    "internal_name": "Forest Frontiers",
                    "name": "Forest Frontiers",
                    "details": "Have 250 guests by October Year 1.",
                },
                {
                    "path": str(sc2),
                    "category": 0,
                    "source": 3,
                    "objective_type": 1,
                    "internal_name": "Crazy Castle",
                    "name": "Crazy Castle",
                    "details": "Have 1500 guests by October Year 4.",
                },
            ]
        )
    )

    parsed = parse_scenarios_idx(idx_file, require_exists=True)
    assert len(parsed) == 2
    assert parsed[0].name == "Forest Frontiers"
    assert parsed[0].source == "rct1"
    assert parsed[0].objective_type == "guestsBy"
    assert parsed[1].name == "Crazy Castle"
    assert parsed[1].source == "rct2"


def test_resolve_scenario_matching_and_errors(tmp_path: Path) -> None:
    direct_file = tmp_path / "Custom Park.sc6"
    direct_file.write_bytes(b"dummy")

    catalog = [
        ScenarioInfo(name="Forest Frontiers", internal_name="Forest Frontiers", path="/rct1/sc0.sc4", source="rct1"),
        ScenarioInfo(name="Dynamite Dunes", internal_name="Dynamite Dunes", path="/rct1/sc1.sc4", source="rct1"),
        ScenarioInfo(
            name="Six Flags Magic Mountain",
            internal_name="Six Flags Magic Mountain",
            path="/rct2/Six Flags Magic Mountain.SC6",
            source="rct2",
        ),
        ScenarioInfo(
            name="Six Flags Over Texas",
            internal_name="Six Flags Over Texas",
            path="/rct2/Six Flags Over Texas.SC6",
            source="rct2",
        ),
    ]

    # Exact case-insensitive
    assert resolve_scenario("forest frontiers", scenarios=catalog).path == "/rct1/sc0.sc4"
    # Filename stem
    assert resolve_scenario("sc1", scenarios=catalog).name == "Dynamite Dunes"
    # Normalized punctuation
    assert resolve_scenario("forest-frontiers!", scenarios=catalog).name == "Forest Frontiers"
    # Unique substring
    assert resolve_scenario("magic mountain", scenarios=catalog).name == "Six Flags Magic Mountain"
    # Direct file path
    assert resolve_scenario(str(direct_file), scenarios=catalog).path == str(direct_file.resolve())

    # Ambiguous substring raises with candidates
    with pytest.raises(ScenarioResolutionError) as exc_ambig:
        resolve_scenario("Six Flags", scenarios=catalog)
    assert len(exc_ambig.value.candidates) == 2

    # Unknown name raises with fuzzy suggestion
    with pytest.raises(ScenarioResolutionError) as exc_miss:
        resolve_scenario("Forest Frontierzz", scenarios=catalog)
    assert "Forest Frontiers" in str(exc_miss.value)


def test_classify_scenario_outcome() -> None:
    assert classify_scenario_outcome("completed") == "won"
    assert classify_scenario_outcome("failed") == "lost"
    assert classify_scenario_outcome("inProgress") is None
    assert classify_scenario_outcome(None) is None


class _FakeBridgeClient:
    """Fake OpenRCT2Client that flips scenario_status after N turns."""

    def __init__(self, terminal_status: str, flip_after_calls: int = 2) -> None:
        self.terminal_status = terminal_status
        self.flip_after_calls = flip_after_calls
        self.status_calls = 0

    def call_raw(
        self, method: str, params: dict[str, Any] | None = None, timeout: float | None = None
    ) -> dict[str, Any]:
        if method == "get_game_status":
            self.status_calls += 1
            status = self.terminal_status if self.status_calls >= self.flip_after_calls else "inProgress"
            return {
                "game_mode": "normal",
                "paused": False,
                "game_speed": 2,
                "has_ui": False,
                "date": {
                    "year": 1,
                    "month": 7,
                    "day": 31,
                    "ticks_elapsed": 1000,
                    "months_elapsed": 8,
                    "month_progress": 0,
                },
                "scenario_status": status,
                "bridge": {
                    "port": 9876,
                    "mode": "enabled",
                    "auto_follow_camera": False,
                    "allow_time_control": True,
                    "allow_raw_actions": True,
                },
            }
        if method == "get_park_summary":
            return {
                "park_name": "Forest Frontiers",
                "scenario_name": "Forest Frontiers",
                "scenario_details": "Have 250 guests",
                "scenario_status": self.terminal_status,
                "objective": {
                    "type": "guestsBy",
                    "guests": 250,
                    "year": 1,
                    "length": 0,
                    "excitement": 0,
                    "park_value": 0,
                    "monthly_income": 0,
                },
                "objective_progress": {
                    "scenario_name": "Forest Frontiers",
                    "scenario_status": self.terminal_status,
                    "objective_type": "guestsBy",
                    "summary": "Have 250 guests by end of Oct Year 1",
                    "current_value": 280 if self.terminal_status == "completed" else 120,
                    "target_value": 250,
                    "remaining": 0,
                    "percent_complete": 100,
                    "has_deadline": True,
                    "deadline_year": 1,
                    "months_remaining": 0,
                    "urgency": self.terminal_status,
                    "park_rating": 900 if self.terminal_status == "completed" else 520,
                    "rating_ok": self.terminal_status == "completed",
                    "recommended_actions": [],
                },
                "date": {
                    "year": 1,
                    "month": 7,
                    "day": 31,
                    "ticks_elapsed": 1000,
                    "months_elapsed": 8,
                    "month_progress": 0,
                },
                "cash": 45000,
                "bank_loan": 100000,
                "max_bank_loan": 100000,
                "park_rating": 900 if self.terminal_status == "completed" else 520,
                "guests": 280 if self.terminal_status == "completed" else 120,
                "suggested_guest_maximum": 350,
                "entrance_fee": 100,
                "park_value": 200000,
                "company_value": 145000,
                "park_size": 1200,
                "is_open": True,
                "no_money": False,
                "free_park_entry": False,
                "unlock_all_prices": False,
                "num_rides": 5,
                "num_staff": 4,
                "weather": {"current": "sunny", "temperature": 22, "next": "sunny", "next_temperature": 22},
                "recent_messages": [],
            }
        raise AssertionError(f"Unexpected RPC call: {method}")

    def close(self) -> None:
        pass


@pytest.mark.parametrize(
    ("terminal_status", "expected_outcome"),
    [("completed", "won"), ("failed", "lost")],
)
def test_runner_stops_on_win_and_loss_and_writes_report(
    tmp_path: Path,
    terminal_status: str,
    expected_outcome: str,
) -> None:
    fake_client = _FakeBridgeClient(terminal_status=terminal_status, flip_after_calls=2)
    scenario = ScenarioInfo(
        name="Forest Frontiers",
        internal_name="Forest Frontiers",
        path="/rct1/sc0.sc4",
        source="rct1",
    )

    async def fake_agy_turn(**_kwargs: Any) -> tuple[AgyCliTurnResult, None]:
        return AgyCliTurnResult(conversation_id="conv-1", status="OK", response="done", duration_seconds=0.5), None

    with (
        patch("rct_agent.runner.OpenRCT2Client", return_value=fake_client),
        patch("rct_agent.runner._run_agy_cli_turn", side_effect=fake_agy_turn),
    ):
        summary = asyncio.run(
            run_realtime_loop(
                backend="agy-cli",
                host="127.0.0.1",
                port=9876,
                user_data_path=None,
                interval_seconds=0.1,
                max_turns=10,
                vertex=False,
                project=None,
                location=None,
                model=None,
                effort="low",
                conversation_id=None,
                stop_on_scenario_end=True,
                scenario=scenario,
                save_dir=tmp_path,
                save_results=True,
            )
        )

    assert isinstance(summary, HeadlessRunSummary)
    assert summary.outcome == expected_outcome
    assert summary.scenario_status == terminal_status
    assert summary.turns == 1
    assert summary.report_path is not None
    report_file = Path(summary.report_path)
    assert report_file.is_file()
    saved_json = json.loads(report_file.read_text(encoding="utf-8"))
    assert saved_json["outcome"] == expected_outcome
    assert saved_json["scenario_name"] == "Forest Frontiers"


def test_real_headless_session_smoke(tmp_path: Path) -> None:
    """Smoke test launching real headless OpenRCT2 with a discovered scenario and exporting a .park save."""
    scenarios = discover_scenarios()
    if not scenarios:
        pytest.skip("No local RCT1/RCT2 scenarios installed (or sandboxed from user_data_dir)")

    # Prefer Forest Frontiers (RCT1) or Electric Fields (RCT2)
    chosen: ScenarioInfo
    for preferred in ("Forest Frontiers", "Electric Fields", "Crazy Castle"):
        try:
            chosen = resolve_scenario(preferred, scenarios=scenarios)
            break
        except ScenarioResolutionError:
            continue
    else:
        chosen = scenarios[0]

    session = HeadlessOpenRCT2Session(
        chosen,
        port=0,  # auto free port (never collides with GUI on 9876)
        initial_speed=4,
    )
    if not session.paths.openrct2_bin or not session.paths.plugin_bundle:
        pytest.skip("Local openrct2-cli or plugin bundle not found")

    try:
        status = session.start(startup_timeout=25.0)
        assert status["game_mode"] == "normal"
        assert status["has_ui"] is False
        assert status["scenario_status"] == "inProgress"

        from rct_agent.client import OpenRCT2Client

        client = OpenRCT2Client(host=session.host, port=session.port, user_data_path=str(session.temp_dir))
        try:
            park = client.call_raw("get_park_summary", timeout=5.0)
            assert park["scenario_name"]
            assert park["objective_progress"]["objective_type"]

            # Verify stepped headless workflow: pause with buildInPauseMode, build while paused,
            # verify unreachable ride cannot be opened, then step 1 day and stay paused.
            paused_res = client.call_raw("set_paused", {"paused": True, "allow_build_while_paused": True}, timeout=5.0)
            assert paused_res["paused"] is True
            assert paused_res["build_in_pause_mode"] is True

            avail = client.call_raw("list_available_rides", {"invented_only": True, "flat_rides_only": True})
            spot = client.call_raw(
                "find_buildable_area", {"width": 5, "height": 5, "flat_only": True, "near_path": False, "limit": 3}
            )
            built: dict[str, Any] | None = None
            if avail.get("rides") and spot.get("candidates"):
                r = avail["rides"][0]
                c = spot["candidates"][0]
                built = client.call_raw(
                    "build_flat_ride",
                    {
                        "ride_type": r["primary_ride_type"],
                        "ride_object": r["object_index"],
                        "tile_x": c["tile_x"] + 2,
                        "tile_y": c["tile_y"] + 2,
                        "auto_connect_paths": False,
                        "open": True,
                    },
                    timeout=10.0,
                )
                assert isinstance(built, dict)
                assert built["ok"] is True
                assert built.get("reachable_from_park_entrance") is False
                assert built.get("opened") is False
                # Direct open attempt on unreachable ride must be refused!
                open_try = client.call_raw(
                    "set_ride_status", {"ride_id": built["ride_id"], "status": "open"}, timeout=5.0
                )
                assert open_try["ok"] is False

            # Verify pre-fetched compact snapshot runs cleanly in milliseconds & reports scenery metrics
            snap_json = _collect_turn_snapshot(client, include_map_overview=True)
            assert snap_json is not None
            snap = json.loads(snap_json)
            assert snap["scenario"]
            assert "objective" in snap and "hygiene" in snap and "map" in snap
            assert "ride_mix" in snap
            assert "scenery_tiles" in snap["hygiene"]
            assert "undecorated_rides" in snap["hygiene"]

            # Verify decorate_ride auto-detects biome cleanly & build_themed_structure places real walls
            if built is not None:
                dec = client.call_raw(
                    "decorate_ride",
                    {"ride_id": built["ride_id"], "density": "light"},
                    timeout=10.0,
                )
                assert dec["ok"] is True
                assert dec.get("detected_biome") in ("temperate", "desert", "snow")

            bldg_spot = client.call_raw(
                "find_buildable_area", {"width": 4, "height": 4, "flat_only": True, "near_path": False, "limit": 2}
            )
            if bldg_spot.get("candidates"):
                bc = bldg_spot["candidates"][0]
                bldg = client.call_raw(
                    "build_themed_structure",
                    {
                        "kind": "landmark_building",
                        "x1": bc["tile_x"],
                        "y1": bc["tile_y"],
                        "x2": bc["tile_x"] + 2,
                        "y2": bc["tile_y"] + 2,
                        "height_tiers": 2,
                    },
                    timeout=10.0,
                )
                assert bldg["ok"] is True
                assert bldg["walls_placed"] >= 8

            snap_after = json.loads(_collect_turn_snapshot(client, include_map_overview=True) or "{}")
            assert "wall_tiles" in snap_after.get("hygiene", {})
            assert "unhoused_stations" in snap_after.get("hygiene", {})

            # Verify 1-call build_food_court and build_garden_plaza work cleanly in real headless OpenRCT2
            fc = client.call_raw("build_food_court", {}, timeout=15.0)
            assert fc["ok"] is True
            assert len(fc.get("stalls_built") or []) >= 2
            assert (fc.get("paths_placed") or 0) >= 8

            gp = client.call_raw("build_garden_plaza", {"size": 5}, timeout=15.0)
            assert gp["ok"] is True
            assert (gp.get("paths_placed") or 0) >= 8
            assert (gp.get("scenery_placed") or 0) >= 4

            # Verify get_map_overview exposes land_price & purchasable land fields
            ov = client.call_raw("get_map_overview", timeout=5.0)
            assert "land_price" in ov and "construction_rights_price" in ov
            assert "land_for_sale" in ov and "construction_rights_for_sale" in ov

            # Verify 1-call multi-station transport ride (2-station Shuttle Miniature Railway/Monorail)
            # places entrance/exit booths on BOTH stations and build_station_building houses BOTH!
            trans_avail = client.call_raw("list_available_rides", {"invented_only": True, "category": "transport"})
            shuttle_ride = next(
                (r for r in (trans_avail.get("rides") or []) if r["primary_ride_type"] in (5, 6)),
                None,
            )
            if shuttle_ride is not None and ov.get("owned_bounds"):
                ob = ov["owned_bounds"]
                mid_x = (ob["min_x"] + ob["max_x"]) // 2
                mid_y = (ob["min_y"] + ob["max_y"]) // 2
                tr = client.call_raw(
                    "build_coaster",
                    {
                        "ride_type": shuttle_ride["primary_ride_type"],
                        "ride_object": shuttle_ride["object_index"],
                        "tile_x": mid_x,
                        "tile_y": mid_y,
                        "pieces": ["station:3", "flat:6", "station:3"],
                        "allow_open_circuit": True,
                        "auto_relocate": True,
                        "auto_connect_paths": True,
                        "status": "testing",
                    },
                    timeout=15.0,
                )
                assert tr["ok"] is True, f"2-station transport failed: {tr}"
                assert tr.get("station_count") == 2
                assert len(tr.get("stations") or []) == 2
                assert tr.get("mode") == 4  # RideMode::shuttle auto-configured!
                sb = client.call_raw("build_station_building", {"ride_id": tr["ride_id"]}, timeout=15.0)
                assert sb["ok"] is True, f"station depot failed: {sb}"
                assert sb.get("stations_housed") == 2
                assert sb.get("booths_enclosed") is True
                assert (sb.get("track_portals_created") or 0) >= 2
                assert sb["walls_placed"] >= 12
                assert sb["roofs_placed"] >= 6

                # Verify mid-course track pass-through show building around the track between stations!
                rb = client.call_raw(
                    "build_ride_building",
                    {"ride_id": tr["ride_id"], "mode": "track_passthrough", "width": 4, "height": 3},
                    timeout=15.0,
                )
                assert rb["ok"] is True, f"pass-through ride building failed: {rb}"
                assert rb.get("building_mode") == "track_passthrough"
                assert (rb.get("track_portals_created") or 0) >= 2
                assert rb["walls_placed"] >= 10
                assert rb["roofs_placed"] >= 4

            # Verify indoor flat-ride hall wrapping the flat ride + booths!
            if built is not None:
                fr_bldg = client.call_raw(
                    "build_ride_building",
                    {"ride_id": built["ride_id"], "mode": "flat_ride"},
                    timeout=15.0,
                )
                assert fr_bldg["ok"] is True, f"indoor flat-ride hall failed: {fr_bldg}"
                assert fr_bldg.get("building_mode") == "flat_ride"
                assert fr_bldg["walls_placed"] >= 8
                assert fr_bldg["roofs_placed"] >= 4

            # Verify Boat Hire dry-shoreline booth placement + navigable return-loop guard!
            water_avail = client.call_raw("list_available_rides", {"invented_only": True, "category": "water"})
            boat_ride = next((r for r in (water_avail.get("rides") or []) if r["primary_ride_type"] == 8), None)
            lake_spot = client.call_raw(
                "find_buildable_area", {"width": 7, "height": 7, "flat_only": True, "near_path": True, "limit": 2}
            )
            if boat_ride is not None and lake_spot.get("candidates"):
                lc = lake_spot["candidates"][0]
                lx, ly, lz = lc["tile_x"], lc["tile_y"], lc["surface_z"]
                client.call_raw(
                    "clear_scenery",
                    {"x1": lx, "y1": ly, "x2": lx + 6, "y2": ly + 6, "clear_small_scenery": True, "clear_walls": True},
                    timeout=10.0,
                )
                client.call_raw("lower_land", {"x1": lx + 1, "y1": ly + 1, "x2": lx + 5, "y2": ly + 6}, timeout=10.0)
                client.call_raw("raise_water", {"x1": lx + 1, "y1": ly + 1, "x2": lx + 5, "y2": ly + 6}, timeout=10.0)
                bh = client.call_raw(
                    "build_coaster",
                    {
                        "ride_type": 8,
                        "ride_object": boat_ride["object_index"],
                        "tile_x": lx + 1,
                        "tile_y": ly + 3,
                        "z": lz,
                        "direction": 1,
                        "pieces": ["station:2"],
                        "allow_open_circuit": True,
                        "auto_relocate": False,
                        "auto_connect_paths": True,
                        "status": "open",
                    },
                    timeout=15.0,
                )
                assert bh["ok"] is True, f"Boat Hire failed: {bh}"
                # Both booths must land on the dry shoreline side (lx), NOT in the lake!
                assert bh["entrance"]["tile_x"] == lx and bh["exit"]["tile_x"] == lx
                assert bh["status"] == "open", f"Valid Boat Hire should open: {bh}"

            step = client.call_raw(
                "step_simulation",
                {"days": 3, "speed": 8, "pause_after": True, "stop_on_scenario_end": True},
                timeout=30.0,
            )
            assert step["days_advanced"] >= 3
            assert step["paused"] is True
            assert step["scenario_status"] in ("inProgress", "completed", "failed")

            exported = session.export_save(client, tmp_path, "smoke-test-export")
            assert exported is not None
            assert exported.is_file()
            assert exported.stat().st_size > 100

            rendered = render_park_screenshot(exported, tmp_path / "smoke-overview.png")
            if rendered is not None:
                assert rendered.is_file()
                assert rendered.stat().st_size > 1000
        finally:
            client.close()
    finally:
        session.stop()

from __future__ import annotations

import contextlib
import json
import socket
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from rct_agent.agy import AgentTurnReport, build_agy_tools
from rct_agent.client import AsyncOpenRCT2Client, OpenRCT2Client, OpenRCT2RpcError
from rct_agent.runner import (
    RunnerConfig,
    TurnExecution,
    _build_turn_prompt,
    _collect_turn_snapshot,
    _format_timelapse_label,
    _resolve_backend,
    run_realtime_loop,
)
from rct_agent.timelapse import (
    TimelapseRecorder,
    annotate_timelapse_frame,
    build_timelapse_gif,
)


class _RecordingMockBridge:
    """In-process TCP NDJSON bridge recording every RPC call and supporting scripted responses."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.error_methods: dict[str, tuple[int, str]] = {}
        self._stop = threading.Event()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self.port = self._sock.getsockname()[1]
        self._sock.listen(8)
        self._sock.settimeout(0.2)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _response_for(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "get_map_overview":
            return {
                "width": 100,
                "height": 100,
                "park_entrances": [{"tile_x": 50, "tile_y": 20, "z": 96, "direction": 1}],
                "owned_bounds": {"min_x": 20, "min_y": 20, "max_x": 80, "max_y": 80, "owned_tile_count": 3600},
                "land_price": 250,
                "construction_rights_price": 150,
                "land_for_sale": {
                    "min_x": 81,
                    "min_y": 20,
                    "max_x": 90,
                    "max_y": 80,
                    "tile_count": 600,
                    "adjacent_sample_rect": {
                        "x1": 81,
                        "y1": 40,
                        "x2": 84,
                        "y2": 43,
                        "tiles": 16,
                        "estimated_cost": 4000,
                    },
                },
                "construction_rights_for_sale": None,
                "num_rides": 4,
                "num_guests": 180,
                "num_staff": 5,
                "num_litter": 0,
            }
        if method == "get_park_summary":
            return {
                "park_name": "Test Park",
                "scenario_name": "Forest Frontiers",
                "scenario_details": "Have 250 guests by October Year 1.",
                "scenario_status": "inProgress",
                "objective": {
                    "type": "guestsBy",
                    "guests": 250,
                    "year": 1,
                    "length": 0,
                    "excitement": 0,
                    "park_value": 0,
                    "monthly_income": 0,
                },
                "date": {
                    "year": 1,
                    "month": 4,
                    "day": 10,
                    "ticks_elapsed": 500,
                    "months_elapsed": 4,
                    "month_progress": 0,
                },
                "cash": 42000,
                "bank_loan": 100000,
                "max_bank_loan": 100000,
                "park_rating": 880,
                "park_rating_warning_days": 0,
                "guests": 180,
                "suggested_guest_maximum": 300,
                "entrance_fee": 100,
                "park_value": 95000,
                "company_value": 37000,
                "park_size": 3600,
                "is_open": True,
                "no_money": False,
                "free_park_entry": False,
                "unlock_all_prices": False,
                "num_rides": 4,
                "num_staff": 5,
                "weather": {"current": "sunny", "temperature": 22, "next": "sunny", "next_temperature": 22},
                "recent_messages": [],
                "objective_progress": {
                    "scenario_name": "Forest Frontiers",
                    "scenario_status": "inProgress",
                    "objective_type": "guestsBy",
                    "summary": "Have 250 guests by Oct Y1",
                    "current_value": 180,
                    "target_value": 250,
                    "remaining": 70,
                    "percent_complete": 72,
                    "has_deadline": True,
                    "deadline_year": 1,
                    "months_remaining": 4,
                    "urgency": "normal",
                    "park_rating": 880,
                    "rating_ok": True,
                    "recommended_actions": ["Add a coaster"],
                },
            }
        if method == "get_guest_summary":
            return {
                "total_guests": 180,
                "avg_happiness": 200,
                "avg_energy": 180,
                "avg_hunger": 150,
                "avg_thirst": 150,
                "avg_nausea": 10,
                "avg_toilet": 150,
                "guests_lost": 0,
                "top_thoughts": [{"thought": "This park is really clean and tidy", "count": 40}],
            }
        if method == "list_rides":
            return {
                "rides": [
                    {
                        "id": 0,
                        "name": "Merry-Go-Round 1",
                        "type": 33,
                        "category": "gentle",
                        "classification": "ride",
                        "status": "open",
                        "price": [15],
                        "excitement": 120,
                        "intensity": 60,
                        "nausea": 50,
                        "total_customers": 50,
                        "guest_count": 6,
                        "total_profit": 400,
                        "running_cost": 20,
                        "value": 300,
                        "age": 2,
                        "downtime": 0,
                        "reliability": 98,
                        "num_vehicles": 1,
                    }
                ]
            }
        if method == "list_available_rides":
            return {
                "rides": [
                    {
                        "object_index": 0,
                        "identifier": "rct2.ride.steam",
                        "name": "Steam Trains",
                        "description": "",
                        "ride_types": [5],
                        "primary_ride_type": 5,
                        "ride_type_name": "Miniature Railway",
                        "category": "transport",
                        "invented": True,
                        "is_stall": False,
                        "flat_track_type": None,
                        "footprint": None,
                        "special_elements": [],
                        "max_height": 10,
                        "min_drop_height": None,
                        "min_num_drops": None,
                    }
                ]
            }
        if method == "list_staff":
            return {
                "staff": [
                    {
                        "id": 1,
                        "name": "Handyman 1",
                        "staff_type": "handyman",
                        "orders": 7,
                        "tile_x": 50,
                        "tile_y": 25,
                        "z": 96,
                    },
                    {
                        "id": 2,
                        "name": "Mechanic 1",
                        "staff_type": "mechanic",
                        "orders": 3,
                        "tile_x": 51,
                        "tile_y": 25,
                        "z": 96,
                    },
                ]
            }
        if method == "audit_park_hygiene":
            return {
                "scenery_tile_count": 32,
                "wall_tile_count": 18,
                "stranded_path_tiles": [],
                "orphan_queue_tiles": [],
                "dead_end_stubs": [],
                "double_wide_path_tiles": [],
                "trapping_banners": [],
                "unconnected_rides": [],
                "closed_empty_rides": [],
                "undecorated_rides": [{"ride_id": 0, "name": "Merry-Go-Round 1", "nearby_scenery": 1}],
                "unhoused_stations": [{"ride_id": 2, "name": "Woodie 1"}],
            }
        if method == "decorate_ride":
            return {"ok": True, "style": params.get("style", "garden"), "total_placed": 12, "total_cost": 450}
        if method == "step_simulation":
            return {
                "ok": True,
                "days_advanced": params.get("days", 3),
                "ticks_advanced": 1000,
                "paused": True,
                "game_speed": params.get("speed", 8),
                "scenario_status": "inProgress",
                "date": {
                    "year": 1,
                    "month": 4,
                    "day": 13,
                    "ticks_elapsed": 1500,
                    "months_elapsed": 4,
                    "month_progress": 0,
                },
                "park_summary": self._response_for("get_park_summary", {}),
                "events": [],
            }
        return {"ok": True, "echo_method": method, "echo_params": params}

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            with conn:
                buf = b""
                while not self._stop.is_set():
                    try:
                        chunk = conn.recv(65536)
                    except OSError:
                        break
                    if not chunk:
                        break
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        if not line.strip():
                            continue
                        req = json.loads(line.decode("utf-8"))
                        method = req["method"]
                        params = req.get("params") or {}
                        self.calls.append((method, params))
                        if method in self.error_methods:
                            code, msg = self.error_methods[method]
                            resp: dict[str, Any] = {
                                "jsonrpc": "2.0",
                                "id": req["id"],
                                "error": {"code": code, "message": msg},
                            }
                        else:
                            resp = {"jsonrpc": "2.0", "id": req["id"], "result": self._response_for(method, params)}
                        conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))

    def close(self) -> None:
        self._stop.set()
        with contextlib.suppress(OSError):
            self._sock.close()
        self._thread.join(timeout=2.0)


@pytest.fixture()
def recording_bridge() -> Iterator[_RecordingMockBridge]:
    srv = _RecordingMockBridge()
    try:
        yield srv
    finally:
        srv.close()


def test_agy_architecture_land_and_management_tools(recording_bridge: _RecordingMockBridge) -> None:
    with OpenRCT2Client(port=recording_bridge.port) as client:
        tools = {fn.__name__: fn for fn in build_agy_tools(client)}

        sb = json.loads(tools["build_station_building"](ride_id=3, enclose_booths=True, height_tiers=2))
        assert sb["ok"] is True
        assert sb["echo_method"] == "build_station_building"
        assert sb["echo_params"]["enclose_booths"] is True

        rb = json.loads(tools["build_ride_building"](ride_id=3, mode="track_passthrough", width=4, height=3))
        assert rb["ok"] is True
        assert rb["echo_method"] == "build_ride_building"
        assert rb["echo_params"]["mode"] == "track_passthrough"

        fc = json.loads(tools["build_food_court"](scenery_group="medieval", add_roofs=True))
        assert fc["ok"] is True
        assert fc["echo_method"] == "build_food_court"

        gp = json.loads(tools["build_garden_plaza"](size=7))
        assert gp["ok"] is True
        assert gp["echo_params"]["size"] == 7

        ts = json.loads(tools["build_themed_structure"](kind="gateway", tile_x=40, tile_y=30, text="CASTLE"))
        assert ts["ok"] is True
        assert ts["echo_params"]["text"] == "CASTLE"

        bl = json.loads(tools["buy_land"](x1=81, y1=40, x2=84, y2=43))
        assert bl["ok"] is True
        bcr = json.loads(tools["buy_construction_rights"](x1=81, y1=40, x2=84, y2=43))
        assert bcr["ok"] is True

        dec = json.loads(tools["decorate_ride"](ride_id=0, style="garden", density="medium"))
        assert dec["ok"] is True

        st = json.loads(tools["step_simulation"](days=5, speed=8))
        assert st["days_advanced"] == 5

        ov = json.loads(tools["get_map_overview"]())
        assert ov["land_price"] == 250
        assert ov["land_for_sale"]["tile_count"] == 600


async def test_clients_raise_rpc_error_on_bridge_failure(recording_bridge: _RecordingMockBridge) -> None:
    recording_bridge.error_methods["set_park_open"] = (-32001, "Agent Bridge is in Observe Only mode.")

    with OpenRCT2Client(port=recording_bridge.port) as sync_client, pytest.raises(OpenRCT2RpcError) as exc_sync:
        sync_client.call_raw("set_park_open", {"open": True})
    assert exc_sync.value.code == -32001

    async with AsyncOpenRCT2Client(port=recording_bridge.port) as async_client:
        with pytest.raises(OpenRCT2RpcError) as exc_async:
            await async_client.call_raw("set_park_open", {"open": True})
        assert exc_async.value.code == -32001


def test_collect_turn_snapshot_full_and_partial_resilience(recording_bridge: _RecordingMockBridge) -> None:
    with OpenRCT2Client(port=recording_bridge.port) as client:
        snap_str = _collect_turn_snapshot(client, include_map_overview=True)
        assert snap_str is not None
        snap = json.loads(snap_str)
        assert snap["scenario"] == "Forest Frontiers"
        assert snap["park_rating"] == 880
        assert snap["map"]["land_price"] == 250
        assert snap["map"]["land_for_sale"]["tile_count"] == 600
        assert snap["hygiene"]["wall_tiles"] == 18
        assert "transport" in snap["missing_categories"]

        # Snapshot remains resilient even if secondary hygiene & staff RPCs fail!
        recording_bridge.error_methods["audit_park_hygiene"] = (-32000, "temporary error")
        recording_bridge.error_methods["list_staff"] = (-32000, "temporary error")
        partial = json.loads(_collect_turn_snapshot(client, include_map_overview=False) or "{}")
        assert partial["scenario"] == "Forest Frontiers"
        assert "hygiene" not in partial


def test_build_turn_prompt_variants_and_backend_resolution() -> None:
    p_stepped = _build_turn_prompt(
        2,
        "enabled",
        is_first_agy_turn=True,
        headless=True,
        scenario_name="Forest Frontiers",
        step_days=10,
        live_snapshot='{"park":{"rating":900}}',
    )
    assert "STEPPED HEADLESS SCENARIO MODE" in p_stepped
    assert "LIVE PARK SNAPSHOT" in p_stepped
    assert "build_ride_building" in p_stepped

    p_observe = _build_turn_prompt(1, "observe_only")
    assert "Observe Only mode" in p_observe

    p_handoff = _build_turn_prompt(5, "enabled", handoff_note="Built 2 coasters", live_snapshot='{"park":{}}')
    assert "Built 2 coasters" in p_handoff

    assert _resolve_backend("sdk", vertex=False) == "sdk"
    assert _resolve_backend("agy-cli", vertex=False) == "agy-cli"
    assert _resolve_backend("auto", vertex=True) == "sdk"
    with (
        patch.dict("os.environ", {"GEMINI_API_KEY": ""}, clear=False),
        patch("shutil.which", return_value="/usr/bin/agy"),
    ):
        assert _resolve_backend("auto", vertex=False) == "agy-cli"


def test_timelapse_label_and_gif_helpers(tmp_path: Path) -> None:
    start_label = _format_timelapse_label(
        "Harmonic Hills",
        0,
        {"date": {"year": 1, "month": 0, "day": 1}, "guests": 0, "park_rating": 0, "num_rides": 0},
    )
    assert start_label == "Harmonic Hills  |  Start  |  Year 1, Mar 1  |  Guests: 0  |  Rating: 0  |  Rides: 0"

    win_label = _format_timelapse_label(
        "Harmonic Hills",
        74,
        {"date": {"year": 4, "month": 0, "day": 1}, "guests": 1416, "park_rating": 892, "num_rides": 24},
        suffix="WON!",
    )
    assert "Turn 74" in win_label
    assert "Guests: 1416" in win_label
    assert win_label.endswith("WON!")

    # Missing inputs fail gracefully without raising.
    assert annotate_timelapse_frame(tmp_path / "missing.png", tmp_path / "out.png") is None
    assert build_timelapse_gif([], tmp_path / "empty.gif") is None

    # Fallback copy when ImageMagick is unavailable.
    src_png = tmp_path / "raw.png"
    src_png.write_bytes(b"\x89PNG\r\n\x1a\nfake")
    out_png = tmp_path / "styled.png"
    with patch("rct_agent.timelapse.find_magick_bin", return_value=None):
        assert annotate_timelapse_frame(src_png, out_png, label="Turn 1") == out_png
        assert out_png.read_bytes() == src_png.read_bytes()
        assert build_timelapse_gif([out_png], tmp_path / "out.gif") is None

    # Verify GIF assembly command passes frame delay and final-frame hold delay cleanly.
    f0 = tmp_path / "f0.png"
    f1 = tmp_path / "f1.png"
    f0.write_bytes(b"\x89PNG\r\n\x1a\n0")
    f1.write_bytes(b"\x89PNG\r\n\x1a\n1")
    out_gif = tmp_path / "park-timelapse.gif"

    def _fake_magick(cmd: list[str], **_kwargs: Any) -> MagicMock:
        Path(cmd[-1]).write_bytes(b"GIF89a...")
        res = MagicMock()
        res.returncode = 0
        return res

    with (
        patch("rct_agent.timelapse.find_magick_bin", return_value=Path("/usr/bin/magick")),
        patch("subprocess.run", side_effect=_fake_magick) as mock_run,
    ):
        built = build_timelapse_gif([f0, f1], out_gif, fps=5.0, final_hold_ms=2500)
        assert built == out_gif
        cmd = mock_run.call_args.args[0]
        assert "-delay" in cmd
        assert "20" in cmd
        assert "250" in cmd
        assert str(f0) in cmd
        assert str(f1) in cmd


def test_timelapse_recorder_lifecycle(tmp_path: Path) -> None:
    park_file = tmp_path / "snap.park"
    park_file.write_bytes(b"ORCA")
    recorder = TimelapseRecorder(frames_dir=tmp_path / "frames", zoom=2, fps=6.0)

    def _fake_render(_park: Path, out: Path, **_kwargs: Any) -> Path:
        out.write_bytes(b"\x89PNG\r\n\x1a\nframe")
        return out

    with (
        patch("rct_agent.timelapse.render_park_screenshot", side_effect=_fake_render),
        patch("rct_agent.timelapse.find_magick_bin", return_value=None),
    ):
        frame = recorder.capture_from_park_file(park_file, label="Harmonic Hills | Start")
        assert frame is not None
        assert frame.is_file()
        assert len(recorder.frame_paths) == 1
        # Temporary raw PNG is cleaned up automatically.
        assert not (tmp_path / "frames" / "raw_0000.png").exists()


async def test_run_realtime_loop_with_injected_client_and_strategy() -> None:
    class _FakeBridgeClient:
        def __init__(self) -> None:
            self.calls: list[tuple[str, dict[str, Any] | None]] = []
            self.step_count = 0
            self.closed = False

        def call_raw(
            self,
            method: str,
            params: dict[str, Any] | None = None,
            *,
            timeout: float | None = None,
        ) -> dict[str, Any]:
            _ = timeout
            self.calls.append((method, params))
            if method == "get_game_status":
                status = "completed" if self.step_count >= 2 else "inProgress"
                return {
                    "game_mode": "normal",
                    "scenario_status": status,
                    "bridge": {"mode": "enabled"},
                    "date": {"year": 1, "month": 0, "day": 1 + self.step_count * 3},
                }
            if method == "step_simulation":
                self.step_count += 1
                status = "completed" if self.step_count >= 2 else "inProgress"
                return {
                    "days_advanced": (params or {}).get("days", 1),
                    "date": {"year": 1, "month": 0, "day": 1 + self.step_count * 3},
                    "guests": 250,
                    "park_rating": 820,
                    "scenario_status": status,
                }
            if method == "get_park_summary":
                return {
                    "scenario_name": "Forest Frontiers",
                    "scenario_status": "completed" if self.step_count >= 2 else "inProgress",
                    "park_rating": 820,
                    "guests": 250,
                    "cash": 5000,
                    "bank_loan": 0,
                    "park_value": 10000,
                    "company_value": 15000,
                    "num_rides": 5,
                    "date": {
                        "year": 1,
                        "month": 0,
                        "day": 7,
                        "ticks_elapsed": 1000,
                        "months_elapsed": 0,
                        "month_progress": 500,
                    },
                    "objective_progress": {"objective_type": "guestsBy", "summary": "Have 250 guests"},
                }
            return {}

        def close(self) -> None:
            self.closed = True

    class _FakeBackend:
        name = "fake"

        def __init__(self) -> None:
            self.prompts: list[str] = []

        async def __aenter__(self) -> _FakeBackend:
            return self

        async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
            return None

        def prepare_turn(self, turn: int) -> tuple[bool, str | None, bool]:
            return (turn == 1), None, (turn == 1)

        async def run_turn(self, prompt: str) -> TurnExecution:
            self.prompts.append(prompt)
            # First turn reports rating < 750 to trigger 3-day rescue stepping.
            rating = 710 if len(self.prompts) == 1 else 840
            return TurnExecution(
                report=AgentTurnReport(
                    park_rating=rating,
                    cash=5000,
                    guests=200,
                    actions_taken=["Built coaster"],
                    next_priority="Expand",
                )
            )

    fake_client = _FakeBridgeClient()
    fake_backend = _FakeBackend()
    cfg = RunnerConfig(
        stop_on_scenario_end=True,
        step_days=10,
        game_speed=8,
        save_results=False,
    )
    summary = await run_realtime_loop(
        config=cfg,
        client=fake_client,
        turn_backend=fake_backend,
    )
    assert summary is not None
    assert summary.outcome == "won"
    assert summary.turns == 2
    assert len(fake_backend.prompts) == 2
    assert not fake_client.closed  # Caller owns injected client.
    step_calls = [params for method, params in fake_client.calls if method == "step_simulation"]
    assert len(step_calls) == 2
    # Turn 1 had rating 710 (<750), so rescue mode clamped step_days to 3.
    assert step_calls[0] is not None and step_calls[0]["days"] == 3
    # Turn 2 had rating 840, so normal cadence used 10 days.
    assert step_calls[1] is not None and step_calls[1]["days"] == 10

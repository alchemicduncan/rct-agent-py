from __future__ import annotations

import asyncio
import inspect
import json
import re
import socket
import threading
from typing import Any

import pytest

from rct_agent import (
    ActionOutcome,
    AgentTurnReport,
    AsyncOpenRCT2Client,
    OpenRCT2Client,
    OpenRCT2RpcError,
    ParkSummaryResult,
    PingResult,
    SceneryBatchResult,
    build_agy_tools,
)
from rct_agent.runner import build_sdk_agent_config, parse_agy_cli_output

PYTHON_IDENT_RE = re.compile(r"^[a-z_][a-z0-9_]*$")


def _sample_ping(port: int) -> dict[str, Any]:
    return {
        "ok": True,
        "api_version": 127,
        "game_mode": "normal",
        "paused": False,
        "game_speed": 0,
        "has_ui": True,
        "bridge": {
            "port": port,
            "mode": "enabled",
            "auto_follow_camera": False,
            "allow_time_control": False,
            "allow_raw_actions": True,
        },
    }


def _sample_park_summary() -> dict[str, Any]:
    return {
        "park_name": "Forest Frontiers",
        "scenario_name": "Forest Frontiers",
        "scenario_details": "Have at least 250 guests in your park at the end of October, Year 1.",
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
            "month": 0,
            "day": 1,
            "ticks_elapsed": 120,
            "months_elapsed": 0,
            "month_progress": 480,
        },
        "cash": 100000,
        "bank_loan": 100000,
        "max_bank_loan": 100000,
        "park_rating": 600,
        "guests": 42,
        "suggested_guest_maximum": 120,
        "entrance_fee": 100,
        "park_value": 15000,
        "company_value": 15000,
        "park_size": 1200,
        "is_open": True,
        "no_money": False,
        "free_park_entry": False,
        "unlock_all_prices": False,
        "num_rides": 2,
        "num_staff": 1,
        "weather": {
            "current": "sunny",
            "temperature": 20,
            "next": "partiallyCloudy",
            "next_temperature": 19,
        },
        "recent_messages": [],
    }


class ThreadedMockBridge:
    def __init__(self) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(5)
        self.port = self._sock.getsockname()[1]
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        self._sock.settimeout(0.2)
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle_conn, args=(conn,), daemon=True).start()

    def _handle_conn(self, conn: socket.socket) -> None:
        with conn:
            rfile = conn.makefile("rb")
            for raw_line in rfile:
                req = json.loads(raw_line.decode("utf-8"))
                req_id = req["id"]
                method = req["method"]
                if method == "ping":
                    resp = {"jsonrpc": "2.0", "id": req_id, "result": _sample_ping(self.port)}
                elif method == "get_park_summary":
                    resp = {"jsonrpc": "2.0", "id": req_id, "result": _sample_park_summary()}
                elif method == "set_park_open":
                    resp = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32002, "message": "Observe Only mode"},
                    }
                elif method == "build_stall":
                    resp = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"ok": True, "cost": 3000, "ride_id": 4, "direction": 0},
                    }
                elif method == "build_flat_ride":
                    resp = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "ok": True,
                            "cost": 6500,
                            "ride_id": 6,
                            "entrance": {
                                "tile_x": 19,
                                "tile_y": 22,
                                "direction": 3,
                                "path_tile_x": 19,
                                "path_tile_y": 23,
                            },
                            "exit": {
                                "tile_x": 20,
                                "tile_y": 22,
                                "direction": 3,
                                "path_tile_x": 20,
                                "path_tile_y": 23,
                            },
                            "auto_connected_entrance": True,
                            "auto_connected_exit": True,
                        },
                    }
                elif method == "build_coaster":
                    resp = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "ok": True,
                            "cost": 32000,
                            "ride_id": 5,
                            "piece_count": 28,
                            "closed_circuit": True,
                            "entrance": {"tile_x": 20, "tile_y": 21, "direction": 3},
                            "exit": {"tile_x": 19, "tile_y": 21, "direction": 3},
                        },
                    }
                elif method == "place_scenery_batch":
                    resp = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "placed_count": 2,
                            "failed_count": 0,
                            "total_cost": 400,
                            "results": [
                                {"tile_x": 10, "tile_y": 10, "ok": True},
                                {"tile_x": 11, "tile_y": 10, "ok": True},
                            ],
                        },
                    }
                elif method == "hire_staff":
                    resp = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"ok": True, "peep_id": 99, "placed": True},
                    }
                else:
                    resp = {"jsonrpc": "2.0", "id": req_id, "result": {"ok": True}}
                conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))

    def close(self) -> None:
        self._stop.set()
        try:
            self._sock.close()
        except OSError:
            pass
        self._thread.join(timeout=2.0)


@pytest.fixture()
def mock_bridge() -> ThreadedMockBridge:
    srv = ThreadedMockBridge()
    try:
        yield srv
    finally:
        srv.close()


async def test_async_client_and_pydantic_models(mock_bridge: ThreadedMockBridge) -> None:
    async with AsyncOpenRCT2Client(port=mock_bridge.port) as client:
        ping = await client.ping()
        assert isinstance(ping, PingResult)
        assert ping.api_version == 127
        assert ping.bridge.auto_follow_camera is False

        park = await client.get_park_summary()
        assert isinstance(park, ParkSummaryResult)
        assert park.park_name == "Forest Frontiers"
        assert park.objective.guests == 250

        stall = await client.build_stall(ride_type=28, ride_object=1, tile_x=10, tile_y=12)
        assert isinstance(stall, ActionOutcome)
        assert stall.ok is True
        assert stall.ride_id == 4

        coaster = await client.build_coaster(
            ride_type=4, ride_object=0, tile_x=20, tile_y=20, preset="hills"
        )
        assert coaster.ok is True
        assert coaster.closed_circuit is True
        assert coaster.ride_id == 5

        flat = await client.build_flat_ride(
            ride_type=33, ride_object=2, tile_x=20, tile_y=20, name="Carousel"
        )
        assert flat.ok is True
        assert flat.ride_id == 6
        assert flat.auto_connected_entrance is True
        assert flat.auto_connected_exit is True
        assert flat.entrance is not None and flat.entrance["direction"] == 3

        scenery = await client.place_scenery_batch(
            [{"object_index": 0, "tile_x": 10, "tile_y": 10}, {"object_index": 0, "tile_x": 11, "tile_y": 10}]
        )
        assert isinstance(scenery, SceneryBatchResult)
        assert scenery.placed_count == 2

        hired = await client.hire_staff("mechanic", tile_x=12, tile_y=12)
        assert hired.ok is True
        assert hired.placed is True
        assert hired.peep_id == 99

        with pytest.raises(OpenRCT2RpcError) as exc_info:
            await client.set_park_open(True)
        assert exc_info.value.code == -32002


def test_sync_client_and_agy_tools(mock_bridge: ThreadedMockBridge) -> None:
    with OpenRCT2Client(port=mock_bridge.port) as client:
        tools = build_agy_tools(client)
        assert len(tools) >= 44

        # Verify every AGY custom tool and parameter name is valid Python snake_case with docstrings
        tool_map = {}
        for fn in tools:
            assert PYTHON_IDENT_RE.match(fn.__name__), f"Invalid tool name: {fn.__name__}"
            assert fn.__doc__ and len(fn.__doc__.strip()) > 10, f"Missing docstring on {fn.__name__}"
            sig = inspect.signature(fn)
            for param_name in sig.parameters:
                assert PYTHON_IDENT_RE.match(param_name), (
                    f"Invalid parameter name: {fn.__name__}.{param_name}"
                )
            tool_map[fn.__name__] = fn

        for required in (
            "get_ride_track_parts",
            "list_scenery_groups",
            "set_ride_appearance",
            "set_ride_setting",
            "set_ride_vehicles",
            "set_ride_name",
            "get_valid_booth_slots",
            "remove_ride_entrance_exit",
            "set_track_brake_speed",
            "set_ride_colour_scheme",
            "build_queue_line",
            "place_maze_tile",
            "carve_maze_path",
            "place_banner",
            "remove_banner",
            "remove_footpath_addition",
            "remove_small_scenery",
            "remove_large_scenery",
            "remove_wall",
            "buy_construction_rights",
            "set_staff_costume",
            "set_staff_name",
            "set_park_name",
            "decorate_ride",
            "build_coaster",
            "place_track_sequence",
            "place_small_scenery",
            "place_scenery_batch",
            "place_large_scenery",
            "place_wall",
            "clear_scenery",
            "list_available_surfaces",
            "raise_land",
            "lower_land",
            "smooth_land",
            "flatten_land",
            "paint_surface",
            "raise_water",
            "lower_water",
            "hire_staff",
            "set_staff_patrol",
            "set_staff_orders",
        ):
            assert required in tool_map, f"Missing AGY tool: {required}"

        ping_json = tool_map["ping_openrct2"]()
        parsed_ping = PingResult.model_validate_json(ping_json)
        assert parsed_ping.ok is True

        park_json = tool_map["get_park_summary"]()
        parsed_park = ParkSummaryResult.model_validate_json(park_json)
        assert parsed_park.guests == 42

        report = AgentTurnReport(
            park_rating=parsed_park.park_rating,
            cash=parsed_park.cash,
            guests=parsed_park.guests,
            actions_taken=["Inspected park"],
            next_priority="Build Burger Bar near entrance",
        )
        assert report.park_rating == 600


def test_parse_agy_cli_output() -> None:
    sample = json.dumps(
        {
            "conversation_id": "conv-123",
            "status": "SUCCESS",
            "response": "Done",
            "duration_seconds": 3.4,
            "structured_output": {
                "park_rating": 650,
                "cash": 95000,
                "guests": 75,
                "actions_taken": ["Built Burger Bar at (12, 14)"],
                "next_priority": "Add Merry-Go-Round",
            },
        }
    )
    cli_res, report = parse_agy_cli_output(sample + "\n")
    assert cli_res.conversation_id == "conv-123"
    assert cli_res.status == "SUCCESS"
    assert report is not None
    assert report.park_rating == 650
    assert report.actions_taken == ["Built Burger Bar at (12, 14)"]


def test_build_sdk_agent_config() -> None:
    client = OpenRCT2Client(port=9876)
    cfg = build_sdk_agent_config(
        client=client,
        port=9876,
        tool_mode="mcp",
        api_key="test-key-placeholder",
    )
    assert cfg.api_key == "test-key-placeholder"
    assert cfg.skills_paths is not None and len(cfg.skills_paths) == 1
    assert cfg.skills_paths[0].endswith(".agents/skills")
    assert cfg.mcp_servers is not None and len(cfg.mcp_servers) == 1
    assert cfg.mcp_servers[0].name == "openrct2"
    assert cfg.compaction_config is not None
    assert cfg.compaction_config.token_threshold == 60_000

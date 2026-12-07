from __future__ import annotations

import asyncio
import json
import os
import platform
import socket
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel

from .models import (
    ActionOutcome,
    BuildQueueLineResult,
    CaptureImageResult,
    DecorateRideResult,
    FinancesResult,
    FindBuildableAreaResult,
    FlattenLandOutcome,
    FootpathLineResult,
    GameEventRecord,
    GameStatusResult,
    GuestInfo,
    GuestSummaryResult,
    MapOverviewResult,
    MapRegionResult,
    MarketingCampaignName,
    MusicCatalogEntry,
    ObjectiveProgressResult,
    ParkSummaryResult,
    PathCatalogResult,
    PathConnectionsResult,
    PingResult,
    ResearchCategoryName,
    ResearchResult,
    RideCatalogEntry,
    RideDetailsResult,
    RideSetSettingName,
    RideStatusName,
    RideSummary,
    RideTrackPartsResult,
    SceneryBatchResult,
    SceneryCatalogEntry,
    SceneryGroupSummary,
    StaffMemberInfo,
    StaffTypeName,
    StepSimulationResult,
    SurfaceCatalogResult,
    TrackSegmentInfo,
)

TModel = TypeVar("TModel", bound=BaseModel)


def default_openrct2_user_data_path() -> Path:
    env_dir = os.environ.get("OPENRCT2_USER_DATA_PATH")
    if env_dir:
        return Path(env_dir)
    sys_name = platform.system()
    if sys_name == "Darwin":
        return Path.home() / "Library" / "Application Support" / "OpenRCT2"
    if sys_name == "Windows":
        return Path.home() / "Documents" / "OpenRCT2"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "OpenRCT2"


class OpenRCT2RpcError(RuntimeError):
    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(f"OpenRCT2 RPC error {code}: {message}")
        self.code = code
        self.rpc_message = message
        self.data = data


class AsyncOpenRCT2Client:
    """Async NDJSON JSON-RPC 2.0 client connecting directly to the OpenRCT2 Agent Bridge plugin."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 9876,
        timeout: float = 30.0,
        user_data_path: str | Path | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self.user_data_path = (
            Path(user_data_path) if user_data_path is not None else default_openrct2_user_data_path()
        )
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._lock = asyncio.Lock()
        self._next_id = 1

    async def __aenter__(self) -> AsyncOpenRCT2Client:
        await self.connect()
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self.close()

    async def connect(self) -> None:
        if self._writer is not None and not self._writer.is_closing():
            return
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port, limit=4 * 1024 * 1024),
            timeout=self.timeout,
        )
        sock = writer.get_extra_info("socket")
        if sock is not None:
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
        self._reader = reader
        self._writer = writer

    async def close(self) -> None:
        if self._writer is not None:
            try:
                self._writer.close()
                await self._writer.wait_closed()
            except OSError:
                pass
        self._reader = None
        self._writer = None

    async def call_raw(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> Any:
        effective_timeout = timeout if timeout is not None else self.timeout
        async with self._lock:
            await self.connect()
            assert self._reader is not None and self._writer is not None

            req_id = self._next_id
            self._next_id += 1
            payload = (
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "method": method,
                        "params": params or {},
                    },
                    separators=(",", ":"),
                )
                + "\n"
            ).encode("utf-8")

            try:
                self._writer.write(payload)
                await asyncio.wait_for(self._writer.drain(), timeout=effective_timeout)
                raw_line = await asyncio.wait_for(
                    self._reader.readline(), timeout=effective_timeout
                )
            except Exception:
                await self.close()
                raise

            if not raw_line:
                await self.close()
                raise ConnectionError("OpenRCT2 Agent Bridge closed the connection")

            resp = json.loads(raw_line.decode("utf-8"))
            if "error" in resp:
                err = resp["error"]
                raise OpenRCT2RpcError(
                    code=int(err.get("code", -32603)),
                    message=str(err.get("message", "Unknown error")),
                    data=err.get("data"),
                )
            return resp.get("result")

    async def _call_model(
        self,
        model: type[TModel],
        method: str,
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> TModel:
        data = await self.call_raw(method, params, timeout=timeout)
        return model.model_validate(data)

    def resolve_screenshot_path(self, filename: str) -> Path:
        return self.user_data_path / "screenshot" / filename

    # --- Status & Simulation ---
    async def ping(self) -> PingResult:
        return await self._call_model(PingResult, "ping")

    async def get_game_status(self) -> GameStatusResult:
        return await self._call_model(GameStatusResult, "get_game_status")

    async def set_paused(
        self, paused: bool, allow_build_while_paused: bool | None = None
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"paused": paused}
        if allow_build_while_paused is not None:
            params["allow_build_while_paused"] = allow_build_while_paused
        return await self.call_raw("set_paused", params)

    async def set_speed(self, speed: int) -> ActionOutcome:
        return await self._call_model(ActionOutcome, "set_speed", {"speed": speed})

    async def step_simulation(
        self,
        *,
        ticks: int | None = None,
        days: int | None = None,
        speed: int | None = None,
        pause_after: bool = True,
        timeout: float = 120.0,
    ) -> StepSimulationResult:
        params: dict[str, Any] = {"pause_after": pause_after}
        if ticks is not None:
            params["ticks"] = ticks
        if days is not None:
            params["days"] = days
        if speed is not None:
            params["speed"] = speed
        return await self._call_model(
            StepSimulationResult, "step_simulation", params, timeout=timeout
        )

    async def save_game(self, filename: str) -> dict[str, Any]:
        return await self.call_raw("save_game", {"filename": filename})

    # --- Park, Finances, Research & Marketing ---
    async def get_park_summary(self) -> ParkSummaryResult:
        return await self._call_model(ParkSummaryResult, "get_park_summary")

    async def get_objective_progress(self) -> ObjectiveProgressResult:
        return await self._call_model(ObjectiveProgressResult, "get_objective_progress")

    async def get_finances(self) -> FinancesResult:
        return await self._call_model(FinancesResult, "get_finances")

    async def get_research(self) -> ResearchResult:
        return await self._call_model(ResearchResult, "get_research")

    async def set_park_open(self, open_park: bool) -> ActionOutcome:
        return await self._call_model(ActionOutcome, "set_park_open", {"open": open_park})

    async def set_entrance_fee(self, fee: int) -> ActionOutcome:
        return await self._call_model(ActionOutcome, "set_entrance_fee", {"fee": fee})

    async def set_loan(self, amount: int) -> ActionOutcome:
        return await self._call_model(ActionOutcome, "set_loan", {"amount": amount})

    async def set_research(
        self, funding: int, priorities: list[ResearchCategoryName]
    ) -> ActionOutcome:
        return await self._call_model(
            ActionOutcome, "set_research", {"funding": funding, "priorities": priorities}
        )

    async def start_marketing(
        self,
        campaign_type: MarketingCampaignName,
        duration_weeks: int,
        item: int = 0,
    ) -> ActionOutcome:
        return await self._call_model(
            ActionOutcome,
            "start_marketing",
            {
                "campaign_type": campaign_type,
                "duration_weeks": duration_weeks,
                "item": item,
            },
        )

    async def buy_land(self, x1: int, y1: int, x2: int, y2: int) -> ActionOutcome:
        return await self._call_model(
            ActionOutcome, "buy_land", {"x1": x1, "y1": y1, "x2": x2, "y2": y2}
        )

    async def set_park_name(self, name: str) -> ActionOutcome:
        return await self._call_model(ActionOutcome, "set_park_name", {"name": name})

    async def buy_construction_rights(self, x1: int, y1: int, x2: int, y2: int) -> ActionOutcome:
        return await self._call_model(
            ActionOutcome, "buy_construction_rights", {"x1": x1, "y1": y1, "x2": x2, "y2": y2}
        )

    # --- Map & Spatial ---
    async def get_map_overview(self) -> MapOverviewResult:
        return await self._call_model(MapOverviewResult, "get_map_overview")

    async def get_map_region(
        self, x: int, y: int, width: int, height: int, detail: str = "compact"
    ) -> MapRegionResult:
        return await self._call_model(
            MapRegionResult,
            "get_map_region",
            {"x": x, "y": y, "width": width, "height": height, "detail": detail},
        )

    async def find_buildable_area(
        self,
        width: int,
        height: int,
        *,
        near_tile_x: int | None = None,
        near_tile_y: int | None = None,
        flat_only: bool = True,
        near_path: bool = True,
        buffer: int | None = None,
        limit: int = 10,
    ) -> FindBuildableAreaResult:
        params: dict[str, Any] = {
            "width": width,
            "height": height,
            "flat_only": flat_only,
            "near_path": near_path,
            "limit": limit,
        }
        if buffer is not None:
            params["buffer"] = buffer
        if near_tile_x is not None:
            params["near_tile_x"] = near_tile_x
        if near_tile_y is not None:
            params["near_tile_y"] = near_tile_y
        return await self._call_model(FindBuildableAreaResult, "find_buildable_area", params)

    async def get_path_connections(
        self, tile_x: int, tile_y: int, z: int | None = None
    ) -> PathConnectionsResult:
        params: dict[str, Any] = {"tile_x": tile_x, "tile_y": tile_y}
        if z is not None:
            params["z"] = z
        return await self._call_model(PathConnectionsResult, "get_path_connections", params)

    # --- Catalog ---
    async def list_available_rides(
        self,
        *,
        invented_only: bool = True,
        stalls_only: bool = False,
        flat_rides_only: bool = False,
        coasters_only: bool = False,
        category: str | None = None,
    ) -> list[RideCatalogEntry]:
        params: dict[str, Any] = {
            "invented_only": invented_only,
            "stalls_only": stalls_only,
            "flat_rides_only": flat_rides_only,
            "coasters_only": coasters_only,
        }
        if category is not None:
            params["category"] = category
        data = await self.call_raw("list_available_rides", params)
        return [RideCatalogEntry.model_validate(r) for r in data.get("rides", [])]

    async def get_ride_track_parts(
        self, ride_type: int, *, include_extra: bool = False, special_only: bool = False
    ) -> RideTrackPartsResult:
        return await self._call_model(
            RideTrackPartsResult,
            "get_ride_track_parts",
            {"ride_type": ride_type, "include_extra": include_extra, "special_only": special_only},
        )

    async def list_available_paths(self) -> PathCatalogResult:
        return await self._call_model(PathCatalogResult, "list_available_paths")

    async def list_scenery_groups(self, *, invented_only: bool = True) -> list[SceneryGroupSummary]:
        data = await self.call_raw("list_scenery_groups", {"invented_only": invented_only})
        return [SceneryGroupSummary.model_validate(g) for g in data.get("groups", [])]

    async def list_available_scenery(
        self,
        object_type: str = "small_scenery",
        invented_only: bool = True,
        scenery_group: str | None = None,
        category: str | None = None,
        limit: int = 200,
    ) -> list[SceneryCatalogEntry]:
        params: dict[str, Any] = {
            "object_type": object_type,
            "invented_only": invented_only,
            "limit": limit,
        }
        if scenery_group is not None:
            params["scenery_group"] = scenery_group
        if category is not None:
            params["category"] = category
        data = await self.call_raw("list_available_scenery", params)
        return [SceneryCatalogEntry.model_validate(item) for item in data.get("items", [])]

    async def list_available_music(self) -> list[MusicCatalogEntry]:
        data = await self.call_raw("list_available_music")
        return [MusicCatalogEntry.model_validate(m) for m in data.get("music", [])]

    async def get_track_segments(self, types: list[int] | None = None) -> list[TrackSegmentInfo]:
        params = {"types": types} if types is not None else {}
        data = await self.call_raw("get_track_segments", params)
        return [TrackSegmentInfo.model_validate(s) for s in data.get("segments", [])]

    # --- Rides & Stalls ---
    async def list_rides(self) -> list[RideSummary]:
        data = await self.call_raw("list_rides")
        return [RideSummary.model_validate(r) for r in data.get("rides", [])]

    async def get_ride_details(self, ride_id: int) -> RideDetailsResult:
        return await self._call_model(RideDetailsResult, "get_ride_details", {"ride_id": ride_id})

    async def build_stall(
        self,
        *,
        ride_type: int,
        ride_object: int,
        tile_x: int,
        tile_y: int,
        z: int | None = None,
        direction: int = 0,
        price: int | None = None,
        open_after: bool = True,
        name: str | None = None,
    ) -> ActionOutcome:
        params: dict[str, Any] = {
            "ride_type": ride_type,
            "ride_object": ride_object,
            "tile_x": tile_x,
            "tile_y": tile_y,
            "direction": direction,
            "open": open_after,
        }
        if z is not None:
            params["z"] = z
        if price is not None:
            params["price"] = price
        if name is not None:
            params["name"] = name
        return await self._call_model(ActionOutcome, "build_stall", params)

    async def build_flat_ride(
        self,
        *,
        ride_type: int,
        ride_object: int,
        tile_x: int,
        tile_y: int,
        entrance_tile_x: int | None = None,
        entrance_tile_y: int | None = None,
        entrance_direction: int | None = None,
        exit_tile_x: int | None = None,
        exit_tile_y: int | None = None,
        exit_direction: int | None = None,
        auto_connect_paths: bool = True,
        queue_length: int = 3,
        z: int | None = None,
        direction: int = 0,
        track_type: int | None = None,
        price: int | None = None,
        open_after: bool = True,
        name: str | None = None,
    ) -> ActionOutcome:
        params: dict[str, Any] = {
            "ride_type": ride_type,
            "ride_object": ride_object,
            "tile_x": tile_x,
            "tile_y": tile_y,
            "direction": direction,
            "auto_connect_paths": auto_connect_paths,
            "queue_length": queue_length,
            "open": open_after,
        }
        if entrance_tile_x is not None and entrance_tile_y is not None:
            params["entrance_tile_x"] = entrance_tile_x
            params["entrance_tile_y"] = entrance_tile_y
        if entrance_direction is not None:
            params["entrance_direction"] = entrance_direction
        if exit_tile_x is not None and exit_tile_y is not None:
            params["exit_tile_x"] = exit_tile_x
            params["exit_tile_y"] = exit_tile_y
        if exit_direction is not None:
            params["exit_direction"] = exit_direction
        if z is not None:
            params["z"] = z
        if track_type is not None:
            params["track_type"] = track_type
        if price is not None:
            params["price"] = price
        if name is not None:
            params["name"] = name
        return await self._call_model(ActionOutcome, "build_flat_ride", params)

    async def create_tracked_ride(
        self,
        *,
        ride_type: int,
        ride_object: int,
        entrance_object: int | None = None,
        colour1: int = 0,
        colour2: int = 0,
        inspection_interval: int = 2,
    ) -> ActionOutcome:
        params: dict[str, Any] = {
            "ride_type": ride_type,
            "ride_object": ride_object,
            "colour1": colour1,
            "colour2": colour2,
            "inspection_interval": inspection_interval,
        }
        if entrance_object is not None:
            params["entrance_object"] = entrance_object
        return await self._call_model(ActionOutcome, "create_tracked_ride", params)

    async def place_track_piece(
        self,
        *,
        ride_id: int,
        tile_x: int,
        tile_y: int,
        z: int,
        direction: int,
        track_type: int,
        ride_type: int | None = None,
        brake_speed: int = 0,
        chain_lift: bool = False,
        query_only: bool = False,
    ) -> ActionOutcome:
        params: dict[str, Any] = {
            "ride_id": ride_id,
            "tile_x": tile_x,
            "tile_y": tile_y,
            "z": z,
            "direction": direction,
            "track_type": track_type,
            "brake_speed": brake_speed,
            "chain_lift": chain_lift,
            "query_only": query_only,
        }
        if ride_type is not None:
            params["ride_type"] = ride_type
        return await self._call_model(ActionOutcome, "place_track_piece", params)

    async def place_ride_entrance_exit(
        self,
        *,
        ride_id: int,
        tile_x: int,
        tile_y: int,
        is_exit: bool,
        direction: int | None = None,
        station: int = 0,
    ) -> ActionOutcome:
        params: dict[str, Any] = {
            "ride_id": ride_id,
            "station": station,
            "tile_x": tile_x,
            "tile_y": tile_y,
            "is_exit": is_exit,
        }
        if direction is not None:
            params["direction"] = direction
        return await self._call_model(
            ActionOutcome,
            "place_ride_entrance_exit",
            params,
        )

    async def set_ride_status(self, ride_id: int, status: RideStatusName) -> ActionOutcome:
        return await self._call_model(
            ActionOutcome, "set_ride_status", {"ride_id": ride_id, "status": status}
        )

    async def set_ride_price(
        self, ride_id: int, price: int, is_primary_price: bool = True
    ) -> ActionOutcome:
        return await self._call_model(
            ActionOutcome,
            "set_ride_price",
            {"ride_id": ride_id, "price": price, "is_primary_price": is_primary_price},
        )

    async def set_ride_setting(
        self, ride_id: int, setting: RideSetSettingName, value: int
    ) -> ActionOutcome:
        return await self._call_model(
            ActionOutcome,
            "set_ride_setting",
            {"ride_id": ride_id, "setting": setting, "value": value},
        )

    async def demolish_ride(self, ride_id: int, renew: bool = False) -> ActionOutcome:
        return await self._call_model(
            ActionOutcome, "demolish_ride", {"ride_id": ride_id, "renew": renew}
        )

    async def set_ride_appearance(
        self,
        ride_id: int,
        *,
        track_colour_main: int | None = None,
        track_colour_additional: int | None = None,
        track_colour_supports: int | None = None,
        vehicle_colour_body: int | None = None,
        vehicle_colour_trim: int | None = None,
        vehicle_colour_tertiary: int | None = None,
        vehicle_colour_scheme: int | None = None,
        entrance_style: int | None = None,
    ) -> ActionOutcome:
        params: dict[str, Any] = {"ride_id": ride_id}
        for key, val in (
            ("track_colour_main", track_colour_main),
            ("track_colour_additional", track_colour_additional),
            ("track_colour_supports", track_colour_supports),
            ("vehicle_colour_body", vehicle_colour_body),
            ("vehicle_colour_trim", vehicle_colour_trim),
            ("vehicle_colour_tertiary", vehicle_colour_tertiary),
            ("vehicle_colour_scheme", vehicle_colour_scheme),
            ("entrance_style", entrance_style),
        ):
            if val is not None:
                params[key] = val
        return await self._call_model(ActionOutcome, "set_ride_appearance", params)

    async def build_queue_line(
        self,
        ride_id: int,
        *,
        station: int = 0,
        target_length: int | None = None,
        max_distance: int | None = None,
        place_queue_tvs: bool = True,
    ) -> BuildQueueLineResult:
        params: dict[str, Any] = {
            "ride_id": ride_id,
            "station": station,
            "place_queue_tvs": place_queue_tvs,
        }
        if target_length is not None:
            params["target_length"] = target_length
        if max_distance is not None:
            params["max_distance"] = max_distance
        return await self._call_model(BuildQueueLineResult, "build_queue_line", params)

    async def get_valid_booth_slots(self, ride_id: int, station: int = 0) -> dict[str, Any]:
        return await self.call_raw("get_valid_booth_slots", {"ride_id": ride_id, "station": station})

    async def set_ride_vehicles(
        self,
        ride_id: int,
        *,
        num_trains: int | None = None,
        cars_per_train: int | None = None,
        ride_object: int | None = None,
        colour: int = 0,
    ) -> ActionOutcome:
        params: dict[str, Any] = {"ride_id": ride_id, "colour": colour}
        if num_trains is not None:
            params["num_trains"] = num_trains
        if cars_per_train is not None:
            params["cars_per_train"] = cars_per_train
        if ride_object is not None:
            params["ride_object"] = ride_object
        return await self._call_model(ActionOutcome, "set_ride_vehicles", params)

    async def set_ride_name(self, ride_id: int, name: str) -> ActionOutcome:
        return await self._call_model(ActionOutcome, "set_ride_name", {"ride_id": ride_id, "name": name})

    async def place_maze_tile(
        self,
        ride_id: int,
        tile_x: int,
        tile_y: int,
        *,
        z: int | None = None,
        maze_entry: int = 0xFFFF,
    ) -> ActionOutcome:
        params: dict[str, Any] = {
            "ride_id": ride_id,
            "tile_x": tile_x,
            "tile_y": tile_y,
            "maze_entry": maze_entry,
        }
        if z is not None:
            params["z"] = z
        return await self._call_model(ActionOutcome, "place_maze_tile", params)

    async def carve_maze_path(
        self,
        ride_id: int,
        tile_x: int,
        tile_y: int,
        *,
        z: int | None = None,
        direction: int = 0,
        mode: str = "build",
        is_initial_placement: bool = False,
    ) -> ActionOutcome:
        params: dict[str, Any] = {
            "ride_id": ride_id,
            "tile_x": tile_x,
            "tile_y": tile_y,
            "direction": direction,
            "mode": mode,
            "is_initial_placement": is_initial_placement,
        }
        if z is not None:
            params["z"] = z
        return await self._call_model(ActionOutcome, "carve_maze_path", params)

    async def remove_ride_entrance_exit(
        self,
        ride_id: int,
        is_exit: bool,
        *,
        station: int = 0,
        tile_x: int | None = None,
        tile_y: int | None = None,
    ) -> ActionOutcome:
        params: dict[str, Any] = {"ride_id": ride_id, "station": station, "is_exit": is_exit}
        if tile_x is not None:
            params["tile_x"] = tile_x
        if tile_y is not None:
            params["tile_y"] = tile_y
        return await self._call_model(ActionOutcome, "remove_ride_entrance_exit", params)

    async def set_track_brake_speed(
        self, tile_x: int, tile_y: int, track_type: int, brake_speed: int, *, z: int | None = None
    ) -> ActionOutcome:
        params: dict[str, Any] = {
            "tile_x": tile_x,
            "tile_y": tile_y,
            "track_type": track_type,
            "brake_speed": brake_speed,
        }
        if z is not None:
            params["z"] = z
        return await self._call_model(ActionOutcome, "set_track_brake_speed", params)

    async def set_ride_colour_scheme(
        self,
        tile_x: int,
        tile_y: int,
        direction: int,
        track_type: int,
        colour_scheme: int,
        *,
        z: int | None = None,
    ) -> ActionOutcome:
        params: dict[str, Any] = {
            "tile_x": tile_x,
            "tile_y": tile_y,
            "direction": direction,
            "track_type": track_type,
            "colour_scheme": colour_scheme,
        }
        if z is not None:
            params["z"] = z
        return await self._call_model(ActionOutcome, "set_ride_colour_scheme", params)

    async def build_coaster(
        self,
        *,
        ride_type: int,
        ride_object: int,
        tile_x: int,
        tile_y: int,
        z: int | None = None,
        direction: int = 0,
        preset: str = "auto",
        pieces: list[str] | None = None,
        auto_close: bool = True,
        allow_open_circuit: bool = False,
        station_length: int = 5,
        lift_height: int = 7,
        turn_direction: str = "right",
        turn_radius: int | None = None,
        banked_turns: bool | None = None,
        entrance_side: str | None = None,
        auto_connect_paths: bool = True,
        queue_length: int = 6,
        price: int | None = None,
        status: str = "open",
        name: str | None = None,
        query_only: bool = False,
    ) -> ActionOutcome:
        params: dict[str, Any] = {
            "ride_type": ride_type,
            "ride_object": ride_object,
            "tile_x": tile_x,
            "tile_y": tile_y,
            "direction": direction,
            "preset": preset,
            "auto_close": auto_close,
            "allow_open_circuit": allow_open_circuit,
            "station_length": station_length,
            "lift_height": lift_height,
            "turn_direction": turn_direction,
            "auto_connect_paths": auto_connect_paths,
            "queue_length": queue_length,
            "status": status,
            "query_only": query_only,
        }
        if z is not None:
            params["z"] = z
        if pieces is not None:
            params["pieces"] = pieces
        if turn_radius is not None:
            params["turn_radius"] = turn_radius
        if banked_turns is not None:
            params["banked_turns"] = banked_turns
        if entrance_side is not None:
            params["entrance_side"] = entrance_side
        if price is not None:
            params["price"] = price
        if name is not None:
            params["name"] = name
        return await self._call_model(ActionOutcome, "build_coaster", params)

    async def place_track_sequence(
        self,
        *,
        ride_id: int,
        tile_x: int,
        tile_y: int,
        z: int,
        direction: int,
        pieces: list[str],
        ride_type: int | None = None,
        query_only: bool = False,
    ) -> ActionOutcome:
        params: dict[str, Any] = {
            "ride_id": ride_id,
            "tile_x": tile_x,
            "tile_y": tile_y,
            "z": z,
            "direction": direction,
            "pieces": pieces,
            "query_only": query_only,
        }
        if ride_type is not None:
            params["ride_type"] = ride_type
        return await self._call_model(ActionOutcome, "place_track_sequence", params)

    # --- Scenery ---
    async def place_small_scenery(
        self,
        object_index: int,
        tile_x: int,
        tile_y: int,
        *,
        z: int | None = None,
        quadrant: int = 0,
        direction: int = 0,
        primary_colour: int = 0,
        secondary_colour: int = 0,
        tertiary_colour: int = 0,
        query_only: bool = False,
    ) -> ActionOutcome:
        params: dict[str, Any] = {
            "object_index": object_index,
            "tile_x": tile_x,
            "tile_y": tile_y,
            "quadrant": quadrant,
            "direction": direction,
            "primary_colour": primary_colour,
            "secondary_colour": secondary_colour,
            "tertiary_colour": tertiary_colour,
            "query_only": query_only,
        }
        if z is not None:
            params["z"] = z
        return await self._call_model(ActionOutcome, "place_small_scenery", params)

    async def place_scenery_batch(self, items: list[dict[str, Any]]) -> SceneryBatchResult:
        return await self._call_model(SceneryBatchResult, "place_scenery_batch", {"items": items})

    async def place_large_scenery(
        self,
        object_index: int,
        tile_x: int,
        tile_y: int,
        *,
        z: int | None = None,
        direction: int = 0,
        primary_colour: int = 0,
        secondary_colour: int = 0,
        tertiary_colour: int = 0,
        query_only: bool = False,
    ) -> ActionOutcome:
        params: dict[str, Any] = {
            "object_index": object_index,
            "tile_x": tile_x,
            "tile_y": tile_y,
            "direction": direction,
            "primary_colour": primary_colour,
            "secondary_colour": secondary_colour,
            "tertiary_colour": tertiary_colour,
            "query_only": query_only,
        }
        if z is not None:
            params["z"] = z
        return await self._call_model(ActionOutcome, "place_large_scenery", params)

    async def place_wall(
        self,
        object_index: int,
        tile_x: int,
        tile_y: int,
        edge: int,
        *,
        z: int | None = None,
        primary_colour: int = 0,
        secondary_colour: int = 0,
        tertiary_colour: int = 0,
        query_only: bool = False,
    ) -> ActionOutcome:
        params: dict[str, Any] = {
            "object_index": object_index,
            "tile_x": tile_x,
            "tile_y": tile_y,
            "edge": edge,
            "primary_colour": primary_colour,
            "secondary_colour": secondary_colour,
            "tertiary_colour": tertiary_colour,
            "query_only": query_only,
        }
        if z is not None:
            params["z"] = z
        return await self._call_model(ActionOutcome, "place_wall", params)

    async def clear_scenery(
        self,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        *,
        clear_small_scenery: bool = True,
        clear_large_scenery: bool = True,
        clear_footpaths: bool = False,
        clear_walls: bool = False,
        clear_path_additions: bool = False,
    ) -> ActionOutcome:
        return await self._call_model(
            ActionOutcome,
            "clear_scenery",
            {
                "x1": x1,
                "y1": y1,
                "x2": x2,
                "y2": y2,
                "clear_small_scenery": clear_small_scenery,
                "clear_large_scenery": clear_large_scenery,
                "clear_footpaths": clear_footpaths,
                "clear_walls": clear_walls,
                "clear_path_additions": clear_path_additions,
            },
        )

    async def decorate_ride(
        self,
        *,
        ride_id: int | None = None,
        x1: int | None = None,
        y1: int | None = None,
        x2: int | None = None,
        y2: int | None = None,
        style: str = "garden",
        scenery_group: str | None = None,
        density: str = "medium",
        add_path_furniture: bool = True,
        budget: int = 10000,
    ) -> DecorateRideResult:
        params: dict[str, Any] = {
            "style": style,
            "density": density,
            "add_path_furniture": add_path_furniture,
            "budget": budget,
        }
        if ride_id is not None:
            params["ride_id"] = ride_id
        if x1 is not None and y1 is not None and x2 is not None and y2 is not None:
            params["x1"] = x1
            params["y1"] = y1
            params["x2"] = x2
            params["y2"] = y2
        if scenery_group is not None:
            params["scenery_group"] = scenery_group
        return await self._call_model(DecorateRideResult, "decorate_ride", params)

    async def remove_small_scenery(
        self, tile_x: int, tile_y: int, object_index: int, *, z: int | None = None, quadrant: int = 0
    ) -> ActionOutcome:
        params: dict[str, Any] = {
            "tile_x": tile_x,
            "tile_y": tile_y,
            "object_index": object_index,
            "quadrant": quadrant,
        }
        if z is not None:
            params["z"] = z
        return await self._call_model(ActionOutcome, "remove_small_scenery", params)

    async def remove_large_scenery(
        self, tile_x: int, tile_y: int, direction: int, *, z: int | None = None, tile_index: int = 0
    ) -> ActionOutcome:
        params: dict[str, Any] = {
            "tile_x": tile_x,
            "tile_y": tile_y,
            "direction": direction,
            "tile_index": tile_index,
        }
        if z is not None:
            params["z"] = z
        return await self._call_model(ActionOutcome, "remove_large_scenery", params)

    async def remove_wall(
        self, tile_x: int, tile_y: int, edge: int, *, z: int | None = None
    ) -> ActionOutcome:
        params: dict[str, Any] = {"tile_x": tile_x, "tile_y": tile_y, "edge": edge}
        if z is not None:
            params["z"] = z
        return await self._call_model(ActionOutcome, "remove_wall", params)

    # --- Landscaping & Water ---
    async def list_available_surfaces(self) -> SurfaceCatalogResult:
        return await self._call_model(SurfaceCatalogResult, "list_available_surfaces")

    async def raise_land(
        self, x1: int, y1: int, x2: int, y2: int, selection_type: int = 4
    ) -> ActionOutcome:
        return await self._call_model(
            ActionOutcome,
            "raise_land",
            {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "selection_type": selection_type},
        )

    async def lower_land(
        self, x1: int, y1: int, x2: int, y2: int, selection_type: int = 4
    ) -> ActionOutcome:
        return await self._call_model(
            ActionOutcome,
            "lower_land",
            {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "selection_type": selection_type},
        )

    async def smooth_land(
        self, x1: int, y1: int, x2: int, y2: int, is_lowering: bool = False, selection_type: int = 4
    ) -> ActionOutcome:
        return await self._call_model(
            ActionOutcome,
            "smooth_land",
            {
                "x1": x1,
                "y1": y1,
                "x2": x2,
                "y2": y2,
                "is_lowering": is_lowering,
                "selection_type": selection_type,
            },
        )

    async def flatten_land(
        self, x1: int, y1: int, x2: int, y2: int, target_z: int | None = None
    ) -> FlattenLandOutcome:
        params: dict[str, Any] = {"x1": x1, "y1": y1, "x2": x2, "y2": y2}
        if target_z is not None:
            params["target_z"] = target_z
        return await self._call_model(FlattenLandOutcome, "flatten_land", params)

    async def paint_surface(
        self,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        surface_style: int | None = None,
        edge_style: int | None = None,
    ) -> ActionOutcome:
        params: dict[str, Any] = {"x1": x1, "y1": y1, "x2": x2, "y2": y2}
        if surface_style is not None:
            params["surface_style"] = surface_style
        if edge_style is not None:
            params["edge_style"] = edge_style
        return await self._call_model(ActionOutcome, "paint_surface", params)

    async def raise_water(self, x1: int, y1: int, x2: int, y2: int) -> ActionOutcome:
        return await self._call_model(
            ActionOutcome, "raise_water", {"x1": x1, "y1": y1, "x2": x2, "y2": y2}
        )

    async def lower_water(self, x1: int, y1: int, x2: int, y2: int) -> ActionOutcome:
        return await self._call_model(
            ActionOutcome, "lower_water", {"x1": x1, "y1": y1, "x2": x2, "y2": y2}
        )

    # --- Paths ---
    async def place_footpath(
        self,
        tile_x: int,
        tile_y: int,
        *,
        z: int | None = None,
        surface_object: int | None = None,
        railings_object: int | None = None,
        is_queue: bool = False,
        slope_direction: int | None = None,
        query_only: bool = False,
    ) -> ActionOutcome:
        params: dict[str, Any] = {
            "tile_x": tile_x,
            "tile_y": tile_y,
            "is_queue": is_queue,
            "query_only": query_only,
        }
        if z is not None:
            params["z"] = z
        if surface_object is not None:
            params["surface_object"] = surface_object
        if railings_object is not None:
            params["railings_object"] = railings_object
        if slope_direction is not None:
            params["slope_direction"] = slope_direction
        return await self._call_model(ActionOutcome, "place_footpath", params)

    async def place_footpath_line(
        self,
        start_tile_x: int,
        start_tile_y: int,
        end_tile_x: int,
        end_tile_y: int,
        *,
        surface_object: int | None = None,
        railings_object: int | None = None,
        is_queue: bool = False,
    ) -> FootpathLineResult:
        params: dict[str, Any] = {
            "start_tile_x": start_tile_x,
            "start_tile_y": start_tile_y,
            "end_tile_x": end_tile_x,
            "end_tile_y": end_tile_y,
            "is_queue": is_queue,
        }
        if surface_object is not None:
            params["surface_object"] = surface_object
        if railings_object is not None:
            params["railings_object"] = railings_object
        return await self._call_model(FootpathLineResult, "place_footpath_line", params)

    async def remove_footpath(
        self, tile_x: int, tile_y: int, z: int | None = None
    ) -> ActionOutcome:
        params: dict[str, Any] = {"tile_x": tile_x, "tile_y": tile_y}
        if z is not None:
            params["z"] = z
        return await self._call_model(ActionOutcome, "remove_footpath", params)

    async def place_footpath_addition(
        self, tile_x: int, tile_y: int, object_index: int, z: int | None = None
    ) -> ActionOutcome:
        params: dict[str, Any] = {
            "tile_x": tile_x,
            "tile_y": tile_y,
            "object_index": object_index,
        }
        if z is not None:
            params["z"] = z
        return await self._call_model(ActionOutcome, "place_footpath_addition", params)

    async def place_banner(
        self,
        tile_x: int,
        tile_y: int,
        *,
        z: int | None = None,
        direction: int = 0,
        object_index: int | None = None,
        primary_colour: int = 0,
        text: str | None = None,
        no_entry: bool = False,
    ) -> ActionOutcome:
        params: dict[str, Any] = {
            "tile_x": tile_x,
            "tile_y": tile_y,
            "direction": direction,
            "primary_colour": primary_colour,
            "no_entry": no_entry,
        }
        if z is not None:
            params["z"] = z
        if object_index is not None:
            params["object_index"] = object_index
        if text is not None:
            params["text"] = text
        return await self._call_model(ActionOutcome, "place_banner", params)

    async def remove_footpath_addition(
        self, tile_x: int, tile_y: int, *, z: int | None = None
    ) -> ActionOutcome:
        params: dict[str, Any] = {"tile_x": tile_x, "tile_y": tile_y}
        if z is not None:
            params["z"] = z
        return await self._call_model(ActionOutcome, "remove_footpath_addition", params)

    async def remove_banner(
        self, tile_x: int, tile_y: int, direction: int, *, z: int | None = None
    ) -> ActionOutcome:
        params: dict[str, Any] = {"tile_x": tile_x, "tile_y": tile_y, "direction": direction}
        if z is not None:
            params["z"] = z
        return await self._call_model(ActionOutcome, "remove_banner", params)

    # --- Staff & Guests ---
    async def list_staff(self) -> list[StaffMemberInfo]:
        data = await self.call_raw("list_staff")
        return [StaffMemberInfo.model_validate(s) for s in data.get("staff", [])]

    async def hire_staff(
        self,
        staff_type: StaffTypeName,
        tile_x: int | None = None,
        tile_y: int | None = None,
        z: int | None = None,
    ) -> ActionOutcome:
        params: dict[str, Any] = {"staff_type": staff_type}
        if tile_x is not None and tile_y is not None:
            params["tile_x"] = tile_x
            params["tile_y"] = tile_y
        if z is not None:
            params["z"] = z
        return await self._call_model(ActionOutcome, "hire_staff", params)

    async def fire_staff(self, staff_id: int) -> ActionOutcome:
        return await self._call_model(ActionOutcome, "fire_staff", {"staff_id": staff_id})

    async def set_staff_orders(self, staff_id: int, orders: int) -> ActionOutcome:
        return await self._call_model(
            ActionOutcome, "set_staff_orders", {"staff_id": staff_id, "orders": orders}
        )

    async def set_staff_patrol(
        self, staff_id: int, x1: int, y1: int, x2: int, y2: int, mode: str = "set"
    ) -> ActionOutcome:
        return await self._call_model(
            ActionOutcome,
            "set_staff_patrol",
            {"staff_id": staff_id, "x1": x1, "y1": y1, "x2": x2, "y2": y2, "mode": mode},
        )

    async def set_staff_costume(self, staff_id: int, costume: int) -> ActionOutcome:
        return await self._call_model(
            ActionOutcome, "set_staff_costume", {"staff_id": staff_id, "costume": costume}
        )

    async def set_staff_name(self, staff_id: int, name: str) -> ActionOutcome:
        return await self._call_model(
            ActionOutcome, "set_staff_name", {"staff_id": staff_id, "name": name}
        )

    async def get_guest_summary(self) -> GuestSummaryResult:
        return await self._call_model(GuestSummaryResult, "get_guest_summary")

    async def list_guests(
        self, filter_mode: str = "all", limit: int = 25, offset: int = 0
    ) -> tuple[int, list[GuestInfo]]:
        data = await self.call_raw(
            "list_guests", {"filter": filter_mode, "limit": limit, "offset": offset}
        )
        guests = [GuestInfo.model_validate(g) for g in data.get("guests", [])]
        return int(data.get("total_matched", len(guests))), guests

    # --- Visual & Camera ---
    async def capture_image(
        self,
        *,
        tile_x: int | None = None,
        tile_y: int | None = None,
        width: int | None = None,
        height: int | None = None,
        zoom: int = 0,
        rotation: int = 0,
        transparent: bool = False,
        filename: str | None = None,
    ) -> CaptureImageResult:
        params: dict[str, Any] = {
            "zoom": zoom,
            "rotation": rotation,
            "transparent": transparent,
        }
        if tile_x is not None and tile_y is not None:
            params["tile_x"] = tile_x
            params["tile_y"] = tile_y
        if width is not None:
            params["width"] = width
        if height is not None:
            params["height"] = height
        if filename is not None:
            params["filename"] = filename
        res = await self._call_model(CaptureImageResult, "capture_image", params)
        res.file_path = str(self.resolve_screenshot_path(res.filename))
        return res

    async def move_camera(
        self,
        tile_x: int,
        tile_y: int,
        *,
        z: int | None = None,
        rotation: int | None = None,
        zoom: int | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"tile_x": tile_x, "tile_y": tile_y}
        if z is not None:
            params["z"] = z
        if rotation is not None:
            params["rotation"] = rotation
        if zoom is not None:
            params["zoom"] = zoom
        return await self.call_raw("move_camera", params)

    # --- Raw Escape Hatch & Events ---
    async def query_action(self, action: str, args: dict[str, Any]) -> ActionOutcome:
        return await self._call_model(
            ActionOutcome, "query_action", {"action": action, "args": args}
        )

    async def execute_action(self, action: str, args: dict[str, Any]) -> ActionOutcome:
        return await self._call_model(
            ActionOutcome, "execute_action", {"action": action, "args": args}
        )

    async def get_events(
        self, since_seq: int = 0, limit: int = 100
    ) -> tuple[int, list[GameEventRecord]]:
        data = await self.call_raw("get_events", {"since_seq": since_seq, "limit": limit})
        events = [GameEventRecord.model_validate(e) for e in data.get("events", [])]
        return int(data.get("latest_seq", since_seq)), events


class OpenRCT2Client:
    """Synchronous NDJSON JSON-RPC 2.0 client (ideal for sync AGY SDK custom tool functions)."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 9876,
        timeout: float = 30.0,
        user_data_path: str | Path | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self.user_data_path = (
            Path(user_data_path) if user_data_path is not None else default_openrct2_user_data_path()
        )
        self._sock: socket.socket | None = None
        self._rfile: Any = None
        self._next_id = 1

    def __enter__(self) -> OpenRCT2Client:
        self.connect()
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def connect(self) -> None:
        if self._sock is not None:
            return
        sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        sock.settimeout(self.timeout)
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        self._sock = sock
        self._rfile = sock.makefile("rb")

    def close(self) -> None:
        if self._rfile is not None:
            try:
                self._rfile.close()
            except OSError:
                pass
            self._rfile = None
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def resolve_screenshot_path(self, filename: str) -> Path:
        return self.user_data_path / "screenshot" / filename

    def call_raw(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> Any:
        self.connect()
        assert self._sock is not None and self._rfile is not None
        if timeout is not None:
            self._sock.settimeout(timeout)
        else:
            self._sock.settimeout(self.timeout)

        req_id = self._next_id
        self._next_id += 1
        payload = (
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "method": method,
                    "params": params or {},
                },
                separators=(",", ":"),
            )
            + "\n"
        ).encode("utf-8")

        try:
            self._sock.sendall(payload)
            raw_line = self._rfile.readline()
        except Exception:
            self.close()
            raise

        if not raw_line:
            self.close()
            raise ConnectionError("OpenRCT2 Agent Bridge closed the connection")

        resp = json.loads(raw_line.decode("utf-8"))
        if "error" in resp:
            err = resp["error"]
            raise OpenRCT2RpcError(
                code=int(err.get("code", -32603)),
                message=str(err.get("message", "Unknown error")),
                data=err.get("data"),
            )
        return resp.get("result")

    def call_model(
        self,
        model: type[TModel],
        method: str,
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> TModel:
        data = self.call_raw(method, params, timeout=timeout)
        return model.model_validate(data)

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from ..client import OpenRCT2Client
from ..models import (
    ActionOutcome,
    BuildQueueLineResult,
    RideDetailsResult,
    RideSummary,
)
from ._common import dump_model as _dump


def build_rides_tools(client: OpenRCT2Client) -> list[Callable[..., str]]:
    """Build rides tool callables bound to `client`."""

    def list_rides() -> str:
        """List all built rides, stalls, and facilities with status, ratings, prices, profit, and stations."""
        data = client.call_raw("list_rides")
        rides = [RideSummary.model_validate(r).model_dump() for r in data.get("rides", [])]
        return json.dumps({"rides": rides}, indent=2)

    def get_ride_details(ride_id: int) -> str:
        """Get full telemetry and track piece count for a single ride.

        Args:
            ride_id: Ride ID.
        """
        return _dump(client.call_model(RideDetailsResult, "get_ride_details", {"ride_id": ride_id}))

    def build_stall(
        ride_type: int,
        ride_object: int,
        tile_x: int,
        tile_y: int,
        direction: int = 0,
        z: int | None = None,
        price: int | None = None,
        open_after: bool = True,
        name: str | None = None,
    ) -> str:
        """Build a 1x1 food/drink stall, shop, toilet, ATM, first aid, or info kiosk atomically.

        Args:
            ride_type: Ride type ID from list_available_rides.
            ride_object: Object index from list_available_rides.
            tile_x: Target tile X.
            tile_y: Target tile Y.
            direction: Facing direction 0..3.
            z: Optional world Z (defaults to tile surface Z).
            price: Optional item price in tenths of currency unit.
            open_after: Open immediately after building (default True).
            name: Optional custom name.
        """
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
        return _dump(client.call_model(ActionOutcome, "build_stall", params))

    def build_flat_ride(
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
        direction: int = 0,
        z: int | None = None,
        price: int | None = None,
        open_after: bool = True,
        name: str | None = None,
    ) -> str:
        """Build a flat ride along with its entrance and exit booths atomically.

        RECOMMENDED: omit entrance/exit coordinates so the bridge automatically selects optimal
        adjacent perimeter slots facing nearby footpaths, enforces exact inward-facing directions,
        and auto-connects queue/exit paths.

        Args:
            ride_type: Ride type ID from list_available_rides.
            ride_object: Object index from list_available_rides.
            tile_x: Origin/center tile X.
            tile_y: Origin/center tile Y.
            entrance_tile_x: Optional entrance booth tile X (omit for auto-placement).
            entrance_tile_y: Optional entrance booth tile Y (omit for auto-placement).
            entrance_direction: Optional hint (exact inward direction is always enforced).
            exit_tile_x: Optional exit booth tile X (omit for auto-placement).
            exit_tile_y: Optional exit booth tile Y (omit for auto-placement).
            exit_direction: Optional hint (exact inward direction is always enforced).
            auto_connect_paths: Automatically connect queue/exit paths to nearby footpaths (default True).
            direction: Ride rotation 0..3.
            z: Optional world Z.
            price: Optional ticket price in tenths of currency unit.
            open_after: Open immediately after building (default True).
            name: Optional custom name.
        """
        params: dict[str, Any] = {
            "ride_type": ride_type,
            "ride_object": ride_object,
            "tile_x": tile_x,
            "tile_y": tile_y,
            "direction": direction,
            "auto_connect_paths": auto_connect_paths,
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
        if price is not None:
            params["price"] = price
        if name is not None:
            params["name"] = name
        return _dump(client.call_model(ActionOutcome, "build_flat_ride", params))

    def set_ride_status(ride_id: int, status: str) -> str:
        """Set ride status to 'closed', 'open', 'testing', or 'simulating'.

        Args:
            ride_id: Ride ID.
            status: Target status.
        """
        return _dump(client.call_model(ActionOutcome, "set_ride_status", {"ride_id": ride_id, "status": status}))

    def set_ride_price(ride_id: int, price: int, is_primary_price: bool = True) -> str:
        """Set ride or stall price in tenths of currency unit.

        Args:
            ride_id: Ride ID.
            price: Price in tenths (e.g. 25 = $2.50).
            is_primary_price: True for primary ticket/item price, False for secondary.
        """
        return _dump(
            client.call_model(
                ActionOutcome,
                "set_ride_price",
                {"ride_id": ride_id, "price": price, "is_primary_price": is_primary_price},
            )
        )

    def demolish_ride(ride_id: int, renew: bool = False) -> str:
        """Demolish or renew an existing ride.

        Args:
            ride_id: Ride ID.
            renew: If True, renew instead of demolish.
        """
        return _dump(client.call_model(ActionOutcome, "demolish_ride", {"ride_id": ride_id, "renew": renew}))

    def set_ride_appearance(
        ride_id: int,
        track_colour_main: int | None = None,
        track_colour_additional: int | None = None,
        track_colour_supports: int | None = None,
        vehicle_colour_body: int | None = None,
        vehicle_colour_trim: int | None = None,
        entrance_style: int | None = None,
    ) -> str:
        """Customize a ride's track/support/vehicle colors and station entrance style.

        Args:
            ride_id: Ride ID.
            track_colour_main: Primary track color 0..31.
            track_colour_additional: Secondary track color 0..31.
            track_colour_supports: Support color 0..31.
            vehicle_colour_body: Vehicle body color 0..31.
            vehicle_colour_trim: Vehicle trim color 0..31.
            entrance_style: Station entrance style index from list_available_paths.
        """
        params: dict[str, Any] = {"ride_id": ride_id}
        for key, val in (
            ("track_colour_main", track_colour_main),
            ("track_colour_additional", track_colour_additional),
            ("track_colour_supports", track_colour_supports),
            ("vehicle_colour_body", vehicle_colour_body),
            ("vehicle_colour_trim", vehicle_colour_trim),
            ("entrance_style", entrance_style),
        ):
            if val is not None:
                params[key] = val
        return _dump(client.call_model(ActionOutcome, "set_ride_appearance", params))

    def build_queue_line(
        ride_id: int,
        target_length: int | None = None,
        station: int = 0,
        place_queue_tvs: bool = True,
    ) -> str:
        """Build a properly-sized, non-branching queue line (2-4 for flat rides, 5-8 for coasters) with optional Queue TVs.

        Args:
            ride_id: Ride ID.
            target_length: Desired queue length in tiles (defaults to 6 for coasters, 3 for flat rides).
            station: Station index (default 0).
            place_queue_tvs: Add Queue TVs automatically on queues >= 4 tiles (default True).
        """
        params: dict[str, Any] = {
            "ride_id": ride_id,
            "station": station,
            "place_queue_tvs": place_queue_tvs,
        }
        if target_length is not None:
            params["target_length"] = target_length
        return _dump(client.call_model(BuildQueueLineResult, "build_queue_line", params))

    def get_valid_booth_slots(ride_id: int, station: int = 0) -> str:
        """Return exact OpenRCT2-valid adjacent entrance/exit booth tiles and inward directions for a ride station.

        Args:
            ride_id: Ride ID.
            station: Station index 0..3 (default 0).
        """
        return json.dumps(
            client.call_raw("get_valid_booth_slots", {"ride_id": ride_id, "station": station}),
            indent=2,
        )

    def set_ride_vehicles(
        ride_id: int,
        num_trains: int | None = None,
        cars_per_train: int | None = None,
        ride_object: int | None = None,
        colour: int = 0,
    ) -> str:
        """Configure number of trains/vehicles (coasters, Go-Karts, Mini Golf, transport rides) or cars per train.

        Args:
            ride_id: Ride ID.
            num_trains: Number of trains or individual vehicles.
            cars_per_train: Number of cars per train.
            ride_object: Optional ride vehicle object index.
            colour: Optional color index when changing ride_object.
        """
        params: dict[str, Any] = {"ride_id": ride_id, "colour": colour}
        if num_trains is not None:
            params["num_trains"] = num_trains
        if cars_per_train is not None:
            params["cars_per_train"] = cars_per_train
        if ride_object is not None:
            params["ride_object"] = ride_object
        return _dump(client.call_model(ActionOutcome, "set_ride_vehicles", params))

    def set_ride_name(ride_id: int, name: str) -> str:
        """Rename an existing ride or stall.

        Args:
            ride_id: Ride ID.
            name: New name.
        """
        return _dump(client.call_model(ActionOutcome, "set_ride_name", {"ride_id": ride_id, "name": name}))

    def set_ride_setting(ride_id: int, setting: str, value: int) -> str:
        """Adjust a ride setting (mode, departure, minWaitingTime, maxWaitingTime, operation, inspectionInterval, liftHillSpeed, numCircuits, music, musicType).

        Args:
            ride_id: Ride ID.
            setting: Setting name.
            value: Integer value or bitmask.
        """
        return _dump(
            client.call_model(
                ActionOutcome, "set_ride_setting", {"ride_id": ride_id, "setting": setting, "value": value}
            )
        )

    def place_maze_tile(
        ride_id: int,
        tile_x: int,
        tile_y: int,
        z: int | None = None,
        maze_entry: int = 0xFFFF,
    ) -> str:
        """Place a Hedge Maze tile belonging to a maze ride.

        Args:
            ride_id: Maze ride ID.
            tile_x: Tile X.
            tile_y: Tile Y.
            z: Optional world Z.
            maze_entry: 16-bit maze wall bitmask.
        """
        params: dict[str, Any] = {
            "ride_id": ride_id,
            "tile_x": tile_x,
            "tile_y": tile_y,
            "maze_entry": maze_entry,
        }
        if z is not None:
            params["z"] = z
        return _dump(client.call_model(ActionOutcome, "place_maze_tile", params))

    def remove_ride_entrance_exit(
        ride_id: int,
        is_exit: bool,
        station: int = 0,
        tile_x: int | None = None,
        tile_y: int | None = None,
    ) -> str:
        """Remove a ride station's entrance or exit booth so it can be relocated cleanly.

        Args:
            ride_id: Ride ID.
            is_exit: True for exit booth, False for entrance booth.
            station: Station index 0..3.
            tile_x: Optional booth tile X.
            tile_y: Optional booth tile Y.
        """
        params: dict[str, Any] = {"ride_id": ride_id, "station": station, "is_exit": is_exit}
        if tile_x is not None:
            params["tile_x"] = tile_x
        if tile_y is not None:
            params["tile_y"] = tile_y
        return _dump(client.call_model(ActionOutcome, "remove_ride_entrance_exit", params))

    def set_track_brake_speed(tile_x: int, tile_y: int, track_type: int, brake_speed: int, z: int | None = None) -> str:
        """Adjust brake or booster speed on an existing coaster track piece.

        Args:
            tile_x: Tile X.
            tile_y: Tile Y.
            track_type: TrackElemType (e.g. 99=brakes, 100=booster).
            brake_speed: Speed value 0..30.
            z: Optional world Z.
        """
        params: dict[str, Any] = {
            "tile_x": tile_x,
            "tile_y": tile_y,
            "track_type": track_type,
            "brake_speed": brake_speed,
        }
        if z is not None:
            params["z"] = z
        return _dump(client.call_model(ActionOutcome, "set_track_brake_speed", params))

    def set_ride_colour_scheme(
        tile_x: int,
        tile_y: int,
        direction: int,
        track_type: int,
        colour_scheme: int,
        z: int | None = None,
    ) -> str:
        """Paint an individual track piece with an alternate color scheme index (0..3).

        Args:
            tile_x: Tile X.
            tile_y: Tile Y.
            direction: Piece direction 0..3.
            track_type: TrackElemType ID.
            colour_scheme: Color scheme index 0..3.
            z: Optional world Z.
        """
        params: dict[str, Any] = {
            "tile_x": tile_x,
            "tile_y": tile_y,
            "direction": direction,
            "track_type": track_type,
            "colour_scheme": colour_scheme,
        }
        if z is not None:
            params["z"] = z
        return _dump(client.call_model(ActionOutcome, "set_ride_colour_scheme", params))

    def carve_maze_path(
        ride_id: int,
        tile_x: int,
        tile_y: int,
        direction: int = 0,
        mode: str = "build",
        z: int | None = None,
    ) -> str:
        """Build, move, or fill Hedge Maze corridors.

        Args:
            ride_id: Maze ride ID.
            tile_x: Tile X.
            tile_y: Tile Y.
            direction: Direction 0..3.
            mode: 'build', 'move', or 'fill'.
            z: Optional world Z.
        """
        params: dict[str, Any] = {
            "ride_id": ride_id,
            "tile_x": tile_x,
            "tile_y": tile_y,
            "direction": direction,
            "mode": mode,
        }
        if z is not None:
            params["z"] = z
        return _dump(client.call_model(ActionOutcome, "carve_maze_path", params))

    def build_coaster(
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
    ) -> str:
        """Build a thrilling closed-circuit roller coaster atomically in one call with auto-closing, colors, and sized queues.

        Args:
            ride_type: Coaster ride type ID from list_available_rides.
            ride_object: Ride object index from list_available_rides.
            tile_x: Station start tile X.
            tile_y: Station start tile Y.
            z: Optional station world Z (defaults to tile surface Z).
            direction: Travel direction 0=-X, 1=+Y, 2=+X, 3=-Y.
            preset: One of 'auto', 'looper', 'corkscrew', 'twister', 'hyper_hills', 'figure_eight', 'helix_drop', 'wild_mouse', 'hills', 'out_and_back', 'oval'.
            pieces: Optional custom track tokens (all 350 TrackElemTypes + macros like loop_left, corkscrew_left, steep_drop:1, helix_right_down:1, photo).
            auto_close: Automatically compute exact 3D closing return track & brakes (default True).
            station_length: Station length in tiles (3..8, default 5).
            lift_height: Lift hill height in 25-deg segments (1..12, default 7).
            turn_direction: 'left' or 'right'.
            turn_radius: Optional 1, 3, or 5 tiles (auto-selected from ride capabilities if omitted).
            banked_turns: Bank high-speed turns when supported.
            entrance_side: 'left' or 'right' side of station for entrance/exit booths.
            auto_connect_paths: Auto-connect exit footpath and sized queue line (default True).
            queue_length: Target queue length in tiles (default 6).
            price: Optional ticket price in tenths of currency unit.
            status: 'closed', 'testing', or 'open' (default 'open').
            name: Optional custom coaster name.
            query_only: Dry-run validate without keeping the coaster.
        """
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
        return _dump(client.call_model(ActionOutcome, "build_coaster", params))

    def place_track_sequence(
        ride_id: int,
        tile_x: int,
        tile_y: int,
        z: int,
        direction: int,
        pieces: list[str],
        ride_type: int | None = None,
        query_only: bool = False,
    ) -> str:
        """Place a sequence of symbolic track pieces on an existing tracked ride in one call.

        Args:
            ride_id: Target ride ID.
            tile_x: Starting tile X.
            tile_y: Starting tile Y.
            z: Starting world Z.
            direction: Starting direction 0..3.
            pieces: Symbolic track tokens (e.g. ['station:4','flat:1','lift:4','right_turn_3']).
            ride_type: Optional ride type override.
            query_only: If True, validate without placing.
        """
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
        return _dump(client.call_model(ActionOutcome, "place_track_sequence", params))

    return [
        list_rides,
        get_ride_details,
        build_stall,
        build_flat_ride,
        set_ride_status,
        set_ride_price,
        demolish_ride,
        set_ride_appearance,
        build_queue_line,
        get_valid_booth_slots,
        set_ride_vehicles,
        set_ride_name,
        set_ride_setting,
        place_maze_tile,
        remove_ride_entrance_exit,
        set_track_brake_speed,
        set_ride_colour_scheme,
        carve_maze_path,
        build_coaster,
        place_track_sequence,
    ]

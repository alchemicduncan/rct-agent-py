from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from ..client import OpenRCT2Client
from ..models import (
    ActionOutcome,
    CaptureImageResult,
    FinancesResult,
    FindBuildableAreaResult,
    GameStatusResult,
    MapOverviewResult,
    MapRegionResult,
    ParkSummaryResult,
    PathCatalogResult,
    PathConnectionsResult,
    PingResult,
    ResearchResult,
    RideTrackPartsResult,
    StepSimulationResult,
    SurfaceCatalogResult,
)
from ._common import dump_model as _dump


def build_park_tools(client: OpenRCT2Client) -> list[Callable[..., str]]:
    """Build park tool callables bound to `client`."""

    def ping_openrct2() -> str:
        """Check connectivity to the running OpenRCT2 Agent Bridge plugin, API version, screen, and menu policy."""
        return _dump(client.call_model(PingResult, "ping"))

    def get_game_status() -> str:
        """Get current OpenRCT2 game mode, in-game date, pause/speed state, scenario status, and bridge permissions."""
        return _dump(client.call_model(GameStatusResult, "get_game_status"))

    def get_park_summary() -> str:
        """Get park cash, bank loan, park rating, guests, scenario objective, weather, and recent park messages."""
        return _dump(client.call_model(ParkSummaryResult, "get_park_summary"))

    def get_finances() -> str:
        """Get financial totals and 16-month expenditure/income history across all categories."""
        return _dump(client.call_model(FinancesResult, "get_finances"))

    def get_research() -> str:
        """Get research funding, priority categories, progress, expected item, and invented/uninvented lists."""
        return _dump(client.call_model(ResearchResult, "get_research"))

    def set_park_open(open_park: bool) -> str:
        """Open or close the park gates.

        Args:
            open_park: True to open the park, False to close it.
        """
        return _dump(client.call_model(ActionOutcome, "set_park_open", {"open": open_park}))

    def set_entrance_fee(fee: int) -> str:
        """Set park entrance fee in tenths of currency unit (e.g. 100 = $10.00).

        Args:
            fee: Entrance fee in tenths of currency unit.
        """
        return _dump(client.call_model(ActionOutcome, "set_entrance_fee", {"fee": fee}))

    def set_loan(amount: int) -> str:
        """Set bank loan amount in tenths of currency unit (e.g. 100000 = $10,000).

        Args:
            amount: Target bank loan amount.
        """
        return _dump(client.call_model(ActionOutcome, "set_loan", {"amount": amount}))

    def set_research(funding: int, priorities: list[str]) -> str:
        """Set research funding level (0..3) and category priorities.

        Args:
            funding: 0=none, 1=minimum, 2=normal, 3=maximum.
            priorities: List of categories from transport, gentle, rollercoaster, thrill, water, shop, scenery.
        """
        return _dump(client.call_model(ActionOutcome, "set_research", {"funding": funding, "priorities": priorities}))

    def start_marketing(campaign_type: str, duration_weeks: int, item: int = 0) -> str:
        """Launch a park or ride marketing campaign.

        Args:
            campaign_type: One of free_park_entry, free_ride, half_price_park_entry, free_food_or_drink, park_advert, ride_advert.
            duration_weeks: Campaign duration in weeks (1..6).
            item: Optional ride ID or shop item ID when applicable.
        """
        return _dump(
            client.call_model(
                ActionOutcome,
                "start_marketing",
                {"campaign_type": campaign_type, "duration_weeks": duration_weeks, "item": item},
            )
        )

    def set_park_name(name: str) -> str:
        """Rename the park.

        Args:
            name: New park name.
        """
        return _dump(client.call_model(ActionOutcome, "set_park_name", {"name": name}))

    def buy_land(x1: int, y1: int, x2: int, y2: int) -> str:
        """Purchase park land ownership for a tile rectangle.

        Args:
            x1: Start tile X.
            y1: Start tile Y.
            x2: End tile X.
            y2: End tile Y.
        """
        return _dump(client.call_model(ActionOutcome, "buy_land", {"x1": x1, "y1": y1, "x2": x2, "y2": y2}))

    def buy_construction_rights(x1: int, y1: int, x2: int, y2: int) -> str:
        """Purchase overhead/underground construction rights for a tile rectangle.

        Args:
            x1: Start tile X.
            y1: Start tile Y.
            x2: End tile X.
            y2: End tile Y.
        """
        return _dump(
            client.call_model(ActionOutcome, "buy_construction_rights", {"x1": x1, "y1": y1, "x2": x2, "y2": y2})
        )

    def get_map_overview() -> str:
        """Get map size, park entrance tile coordinates, owned land bounds, and entity counts."""
        return _dump(client.call_model(MapOverviewResult, "get_map_overview"))

    def get_map_region(x: int, y: int, width: int, height: int, detail: str = "compact") -> str:
        """Inspect a tile window (max 32x32) with an ASCII minimap and per-tile terrain, ownership, paths, and rides.

        Args:
            x: Top-left tile X.
            y: Top-left tile Y.
            width: Width in tiles (1..32).
            height: Height in tiles (1..32).
            detail: 'compact' or 'full'.
        """
        return _dump(
            client.call_model(
                MapRegionResult,
                "get_map_region",
                {"x": x, "y": y, "width": width, "height": height, "detail": detail},
            )
        )

    def find_buildable_area(
        width: int,
        height: int,
        near_tile_x: int | None = None,
        near_tile_y: int | None = None,
        flat_only: bool = True,
        near_path: bool = True,
        limit: int = 10,
    ) -> str:
        """Find clear owned rectangles of size width x height ranked by path proximity.

        Args:
            width: Required width in tiles (1..12).
            height: Required height in tiles (1..12).
            near_tile_x: Optional preferred tile X.
            near_tile_y: Optional preferred tile Y.
            flat_only: Require uniform flat terrain (default True).
            near_path: Prioritize spots adjacent to existing paths (default True).
            limit: Maximum candidates to return (default 10).
        """
        params: dict[str, Any] = {
            "width": width,
            "height": height,
            "flat_only": flat_only,
            "near_path": near_path,
            "limit": limit,
        }
        if near_tile_x is not None:
            params["near_tile_x"] = near_tile_x
        if near_tile_y is not None:
            params["near_tile_y"] = near_tile_y
        return _dump(client.call_model(FindBuildableAreaResult, "find_buildable_area", params))

    def get_path_connections(tile_x: int, tile_y: int, z: int | None = None) -> str:
        """Inspect neighboring footpath connections from a tile using PathNavigator.

        Args:
            tile_x: Tile X coordinate.
            tile_y: Tile Y coordinate.
            z: Optional world Z coordinate.
        """
        params: dict[str, Any] = {"tile_x": tile_x, "tile_y": tile_y}
        if z is not None:
            params["z"] = z
        return _dump(client.call_model(PathConnectionsResult, "get_path_connections", params))

    def list_available_rides(
        invented_only: bool = True,
        stalls_only: bool = False,
        flat_rides_only: bool = False,
        coasters_only: bool = False,
        category: str | None = None,
    ) -> str:
        """List ALL buildable coasters, flat rides, water/transport rides, and shops with special_elements and requirements.

        Args:
            invented_only: Only return researched items (default True).
            stalls_only: Only return 1x1 shops/stalls/facilities.
            flat_rides_only: Only return flat rides.
            coasters_only: Only return roller coasters.
            category: Optional filter ('rollercoaster', 'gentle', 'thrill', 'water', 'transport', 'shop').
        """
        params: dict[str, Any] = {
            "invented_only": invented_only,
            "stalls_only": stalls_only,
            "flat_rides_only": flat_rides_only,
            "coasters_only": coasters_only,
        }
        if category is not None:
            params["category"] = category
        data = client.call_raw("list_available_rides", params)
        return json.dumps(data, indent=2)

    def get_ride_track_parts(ride_type: int, include_extra: bool = False, special_only: bool = False) -> str:
        """List EVERY supported OpenRCT2 track piece and compound macro for a specific ride_type (loops, corkscrews, steep drops, helices, etc.).

        Args:
            ride_type: Ride type ID from list_available_rides.
            include_extra: Include extra/cheat track groups (default False).
            special_only: Only return special elements like inversions, helices, banked turns, photos, boosters.
        """
        return _dump(
            client.call_model(
                RideTrackPartsResult,
                "get_ride_track_parts",
                {"ride_type": ride_type, "include_extra": include_extra, "special_only": special_only},
            )
        )

    def list_available_paths() -> str:
        """List ALL loaded footpath surfaces, railings, classified additions (bench/bin/lamp/queue_tv), and station entrance styles."""
        return _dump(client.call_model(PathCatalogResult, "list_available_paths"))

    def list_scenery_groups(invented_only: bool = True) -> str:
        """List ALL loaded scenery theme packs (Trees, Gardens, Pirate, Medieval, Sci-Fi, etc.) for cohesive theming.

        Args:
            invented_only: Only return researched scenery groups (default True).
        """
        data = client.call_raw("list_scenery_groups", {"invented_only": invented_only})
        return json.dumps(data, indent=2)

    def list_available_scenery(object_type: str = "small_scenery", invented_only: bool = True, limit: int = 100) -> str:
        """List loaded small scenery, large scenery, or wall objects.

        Args:
            object_type: One of 'small_scenery', 'large_scenery', 'wall'.
            invented_only: Only return researched scenery (default True).
            limit: Maximum items to return.
        """
        data = client.call_raw(
            "list_available_scenery",
            {"object_type": object_type, "invented_only": invented_only, "limit": limit},
        )
        return json.dumps(data, indent=2)

    def list_available_surfaces() -> str:
        """List loaded terrain surface textures (grass, sand, dirt, rock, etc.) and cliff edge styles."""
        return _dump(client.call_model(SurfaceCatalogResult, "list_available_surfaces"))

    def get_events(since_seq: int = 0, limit: int = 100) -> str:
        """Poll buffered in-game events (ride breakdowns, crashes, map/scenario changes).

        Args:
            since_seq: Only return events with seq > since_seq.
            limit: Maximum events to return.
        """
        data = client.call_raw("get_events", {"since_seq": since_seq, "limit": limit})
        return json.dumps(data, indent=2)

    def capture_view(
        tile_x: int | None = None,
        tile_y: int | None = None,
        width: int = 800,
        height: int = 600,
        zoom: int = 0,
        rotation: int = 0,
    ) -> str:
        """Render an offscreen PNG snapshot of the park and return its resolved local file_path.

        Args:
            tile_x: Optional center tile X (omit for giant full-park screenshot).
            tile_y: Optional center tile Y.
            width: Image width in pixels when centered on a tile.
            height: Image height in pixels when centered on a tile.
            zoom: Zoom level (-2..4; 0 is 1:1).
            rotation: Camera rotation 0..3.
        """
        params: dict[str, Any] = {"zoom": zoom, "rotation": rotation}
        if tile_x is not None and tile_y is not None:
            params["tile_x"] = tile_x
            params["tile_y"] = tile_y
            params["width"] = width
            params["height"] = height
        res = client.call_model(CaptureImageResult, "capture_image", params)
        res.file_path = str(client.resolve_screenshot_path(res.filename))
        return _dump(res)

    def step_simulation(
        ticks: int | None = None,
        days: int | None = None,
        speed: int | None = None,
        pause_after: bool = True,
    ) -> str:
        """Advance simulation by N ticks or days (requires Allow Time/Speed Control in the Agent Bridge menu).

        Args:
            ticks: Optional number of game ticks (40 ticks = 1s at normal speed).
            days: Optional number of in-game days.
            speed: Optional temporary speed 0..4 during the step.
            pause_after: Re-pause after stepping completes (default True).
        """
        params: dict[str, Any] = {"pause_after": pause_after}
        if ticks is not None:
            params["ticks"] = ticks
        if days is not None:
            params["days"] = days
        if speed is not None:
            params["speed"] = speed
        return _dump(client.call_model(StepSimulationResult, "step_simulation", params, timeout=120.0))

    def raw_query_action(action: str, args_json: str) -> str:
        """Dry-run any raw OpenRCT2 Plugin API GameAction without mutating state.

        Args:
            action: OpenRCT2 ActionType name (e.g. 'smallsceneryplace').
            args_json: JSON object string of raw OpenRCT2 action arguments.
        """
        args = json.loads(args_json)
        return _dump(client.call_model(ActionOutcome, "query_action", {"action": action, "args": args}))

    def raw_execute_action(action: str, args_json: str) -> str:
        """Execute any raw OpenRCT2 Plugin API GameAction directly.

        Args:
            action: OpenRCT2 ActionType name (e.g. 'smallsceneryplace').
            args_json: JSON object string of raw OpenRCT2 action arguments.
        """
        args = json.loads(args_json)
        return _dump(client.call_model(ActionOutcome, "execute_action", {"action": action, "args": args}))

    return [
        ping_openrct2,
        get_game_status,
        get_park_summary,
        get_finances,
        get_research,
        set_park_open,
        set_entrance_fee,
        set_loan,
        set_research,
        start_marketing,
        set_park_name,
        buy_land,
        buy_construction_rights,
        get_map_overview,
        get_map_region,
        find_buildable_area,
        get_path_connections,
        list_available_rides,
        get_ride_track_parts,
        list_available_paths,
        list_scenery_groups,
        list_available_scenery,
        list_available_surfaces,
        get_events,
        capture_view,
        step_simulation,
        raw_query_action,
        raw_execute_action,
    ]

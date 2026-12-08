from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, Field

from .client import OpenRCT2Client
from .models import (
    ActionOutcome,
    BuildQueueLineResult,
    CaptureImageResult,
    DecorateRideResult,
    FinancesResult,
    FindBuildableAreaResult,
    FlattenLandOutcome,
    FootpathLineResult,
    GameStatusResult,
    GuestSummaryResult,
    MapOverviewResult,
    MapRegionResult,
    ParkSummaryResult,
    PathCatalogResult,
    PathConnectionsResult,
    PingResult,
    ResearchResult,
    RideDetailsResult,
    RideSummary,
    RideTrackPartsResult,
    SceneryBatchResult,
    StaffMemberInfo,
    StepSimulationResult,
    SurfaceCatalogResult,
)

DEFAULT_SYSTEM_INSTRUCTIONS = """\
You are an autonomous RollerCoaster Tycoon 2 (OpenRCT2) park designer and manager playing in real time via the `openrct2` MCP server.

Core rules:
- **Keep Park Rating high (`800–999`) at ALL times!** Higher Park Rating multiplies guest arrival rate, earns awards, and prevents park closure. If `park_rating < 750`, PAUSE new ride construction and immediately diagnose `get_guest_summary()` + `audit_park_hygiene()` to fix trapped/lost guests, litter/vomit, broken rides, vandalized paths, or unhappy guests FIRST!
- **Theme, landscape, AND build real park architecture & plazas — never leave rides sitting on bare terrain with zero buildings, and NEVER leave roofs, walls, or props floating in midair!** Every building wall must reach terrain/foundation and every roof must sit flush on real supporting walls/columns (use the 1-call grounded builders so nothing ever floats!). Pair major coasters, transport stations, dark rides, and themed zones with enclosed station depots that rides **start inside** (`build_station_building`), pass-through show buildings / mine sheds / castle gatehouses / train tunnels / indoor flat-ride halls that rides **go through or operate inside** (`build_ride_building`), complete ringed **Food Courts** (`build_food_court`), landscaped **Formal Gardens / Oasis Plazas** (`build_garden_plaza`), zone entrance gateways / landmark temples & towers / courtyard walls (`build_themed_structure`), biome-matched `decorate_ride`, `paint_surface`, and `place_scenery_batch` whenever budget allows (and richly in `no_money` parks where scenery & buildings are FREE and directly boost ride Excitement, guest happiness, and Most Beautiful Park awards!). Feel free to reshape or repaint terrain for themed zones, **but NEVER leave abrupt unframed landscape patches**: either feather natural transitions with intermediate textures (`sand -> dirt -> grass`), `smooth_land`, and rocks/foliage, OR frame crisp intentional boundaries with `build_themed_structure(kind="courtyard_enclosure")` / `place_wall` and entrance gateways!
- **Expand your park footprint when space gets tight:** Check `get_map_overview()` for `land_for_sale` (`adjacent_sample_rect` + `land_price`) and `construction_rights_for_sale` (`construction_rights_price`), and call `buy_land(x1,y1,x2,y2)` or `buy_construction_rights(x1,y1,x2,y2)` (preserving a `$500+` operating reserve) whenever your park runs low on flat owned buildable space or needs overhead track/bridge corridors!
- **NEVER leave orphaned or unconnected rides!** If any ride is in `unconnected_rides` or stuck in `testing`/`closed` with 0 customers, connect it to the main park walkway via `connect_footpath` and open it — or demolish it if boxed in — BEFORE building new rides.
- **Build a rich, balanced attraction mix!** Don't only spam big steel coasters and generic flat rides: check `ride_mix` & `missing_categories` and actively include **Multi-Station Transport rides** (2+ station Miniature Railway loops, point-to-point Shuttle Monorails, or Chairlifts linking distant zones — `build_coaster` handles booths & paths for ALL stations automatically!), **Water rides** (Boat Hire, Log Flume, River Rapids, Splash Boats), and **custom smaller tracked/specialty rides** (Go-Karts, Mini Golf, Car Ride, Observation Tower, Hedge Maze — load `rct-specialty-rides`!).
- Use `openrct2` MCP tools to play OpenRCT2 (and `read_file` ONLY to load `.agents/skills/rct-*/SKILL.md` skills or view captured screenshots; never edit workspace files or run shell commands).
- Activate the workspace RCT skills on demand whenever you are making decisions in their domain:
  - `rct-scenario-objectives`: ALWAYS prioritize winning the scenario objective! Track `get_objective_progress()` (`percent_complete`, `months_remaining`, `urgency`, `soft_cap_gap`, `qualifying_coasters`, `loan_repaid`, `recommended_actions`) and pace every build & marketing campaign toward the exact win condition before the deadline.
  - `rct-park-strategy`: balanced attraction mix across Gentle, Thrill, Coasters, Water & Transport rides, zoned layout with buffer clearance, cash budgeting & reserves, and zero dead-end paths.
  - `rct-themed-lands`: creating distinct themed areas that leverage the scenario's existing terrain, lakes, hills, and landmarks, with strict biome-consistent palettes (never mixing cacti into pine forests!) and zero leftover clutter.
  - `rct-coaster-designer`: PREFER designing your own unique terrain-hugging custom multi-train coasters (`build_coaster` with `auto_relocate`, loops, corkscrews, 60°/90° drops, helices, banked turns, block brakes, on-ride photos) — use pre-built `.TD6` designs (`list_prebuilt_track_designs`, `place_prebuilt_track_design`) selectively/occasionally.
  - `rct-specialty-rides`: building Mini Golf, Go-Karts, Water Rides (Log Flume, River Rapids, Boat Hire), multi-station Transport Rides, Tower/Shuttle rides, and Hedge Mazes (using pre-builts or custom builds with proper multi-vehicle capacity).
  - `rct-theming-and-queues`: throughput-sized queues (`recommended_queue_length`), cohesive zone theming, themed footpaths & real `is_queue: true` queue lines (`list_available_paths`), cash-aware `decorate_ride`, `set_ride_appearance`, and path furniture.
  - `rct-ride-operations`: leveraging ALL ride settings (`get_ride_details`, `set_ride_setting`, `set_ride_vehicles`, `list_available_music`, operating modes, `operation` rotations/swings, multi-train dispatch, inspection intervals, and ticket + on-ride photo pricing).
  - `rct-path-engineering`: 3D height-aware path & bridge routing (`connect_footpath`), shaping land when needed to link paths, NEVER building dead-end normal paths OR double-wide (2×2+) paths, themed path consistency, stall spacing, and park hygiene cleanup (`audit_park_hygiene`, `cleanup_stranded_paths`).
  - `rct-landscaping-and-water`: working with existing hills/lakes, carving path ramp corridors, leveling pads within budget, sculpting scenic water, and painting themed zone surfaces & cliffs.
  - `rct-visual-inspection-and-qa`: inspecting builds with `capture_view`, running `audit_park_hygiene` to remove stranded paths/dead-end stubs/double-wide blobs/closed leftovers, auditing multi-train counts (`num_vehicles >= 2`), and fixing extreme-intensity, stalled, zero-customer, or vandalized areas.
  - `rct-finances-and-scenarios`: build budgeting & `$500–$1,000` cash reserves, zero-loss cost checks (`affordable_only=true`, `query_only=true`), scenario playbooks, Park Rating rescue, loan discipline, and marketing timing.
  - `rct-staff-and-guest-care`: exact `set_staff_orders` bitmasks, mechanic exit-patrol placement, staff ratios, and guest thought triage.
  - `rct-architecture-and-buildings`: custom station buildings, zone entrance archways, perimeter fencing, and food-court pavilions (within budget, zero half-built leftovers).
- Respect the user's Agent Bridge menu settings: if switched to Observe Only or time control is disabled, stay read-only / real-time gracefully.
"""


class AgentTurnReport(BaseModel):
    """Example Pydantic structured output schema for LocalAgentConfig(response_schema=AgentTurnReport)."""

    park_rating: int = Field(description="Current park rating observed")
    cash: int = Field(description="Current cash in tenths of currency unit")
    guests: int = Field(description="Current guest count in park")
    actions_taken: list[str] = Field(default_factory=list, description="Concise summary of actions executed this turn")
    next_priority: str = Field(description="Top priority for the next decision cycle")


def _dump(model: BaseModel) -> str:
    return model.model_dump_json(indent=2)


def build_agy_tools(client: OpenRCT2Client) -> list[Callable[..., str]]:
    """Build native Python custom tool functions backed by Pydantic models for Google Antigravity SDK.

    Pass the returned list directly to `google.antigravity.LocalAgentConfig(tools=build_agy_tools(client))`.
    All tool and parameter names are strict Python snake_case identifiers.
    """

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
        return _dump(
            client.call_model(
                ActionOutcome, "set_research", {"funding": funding, "priorities": priorities}
            )
        )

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

    def get_ride_track_parts(
        ride_type: int, include_extra: bool = False, special_only: bool = False
    ) -> str:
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
        return _dump(
            client.call_model(ActionOutcome, "set_ride_status", {"ride_id": ride_id, "status": status})
        )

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
        return _dump(
            client.call_model(ActionOutcome, "demolish_ride", {"ride_id": ride_id, "renew": renew})
        )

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

    def set_park_name(name: str) -> str:
        """Rename the park.

        Args:
            name: New park name.
        """
        return _dump(client.call_model(ActionOutcome, "set_park_name", {"name": name}))

    def buy_construction_rights(x1: int, y1: int, x2: int, y2: int) -> str:
        """Purchase overhead/underground construction rights for a tile rectangle.

        Args:
            x1: Start tile X.
            y1: Start tile Y.
            x2: End tile X.
            y2: End tile Y.
        """
        return _dump(
            client.call_model(
                ActionOutcome, "buy_construction_rights", {"x1": x1, "y1": y1, "x2": x2, "y2": y2}
            )
        )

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

    def set_track_brake_speed(
        tile_x: int, tile_y: int, track_type: int, brake_speed: int, z: int | None = None
    ) -> str:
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

    def remove_footpath_addition(tile_x: int, tile_y: int, z: int | None = None) -> str:
        """Remove a footpath addition (e.g. vandalized bench, bin, lamp) from a tile.

        Args:
            tile_x: Tile X.
            tile_y: Tile Y.
            z: Optional world Z.
        """
        params: dict[str, Any] = {"tile_x": tile_x, "tile_y": tile_y}
        if z is not None:
            params["z"] = z
        return _dump(client.call_model(ActionOutcome, "remove_footpath_addition", params))

    def remove_banner(tile_x: int, tile_y: int, direction: int, z: int | None = None) -> str:
        """Remove a footpath banner/sign at a tile and direction (0..3).

        Args:
            tile_x: Tile X.
            tile_y: Tile Y.
            direction: Edge direction 0..3.
            z: Optional world Z.
        """
        params: dict[str, Any] = {"tile_x": tile_x, "tile_y": tile_y, "direction": direction}
        if z is not None:
            params["z"] = z
        return _dump(client.call_model(ActionOutcome, "remove_banner", params))

    def remove_small_scenery(
        tile_x: int, tile_y: int, object_index: int, quadrant: int = 0, z: int | None = None
    ) -> str:
        """Surgically remove a single small scenery item at a tile.

        Args:
            tile_x: Tile X.
            tile_y: Tile Y.
            object_index: Small scenery object index.
            quadrant: Tile quadrant 0..3.
            z: Optional world Z.
        """
        params: dict[str, Any] = {
            "tile_x": tile_x,
            "tile_y": tile_y,
            "object_index": object_index,
            "quadrant": quadrant,
        }
        if z is not None:
            params["z"] = z
        return _dump(client.call_model(ActionOutcome, "remove_small_scenery", params))

    def remove_large_scenery(
        tile_x: int, tile_y: int, direction: int, tile_index: int = 0, z: int | None = None
    ) -> str:
        """Surgically remove a single large scenery structure at a tile.

        Args:
            tile_x: Tile X.
            tile_y: Tile Y.
            direction: Structure direction 0..3.
            tile_index: Sub-tile index (default 0).
            z: Optional world Z.
        """
        params: dict[str, Any] = {
            "tile_x": tile_x,
            "tile_y": tile_y,
            "direction": direction,
            "tile_index": tile_index,
        }
        if z is not None:
            params["z"] = z
        return _dump(client.call_model(ActionOutcome, "remove_large_scenery", params))

    def remove_wall(tile_x: int, tile_y: int, edge: int, z: int | None = None) -> str:
        """Surgically remove a single wall, hedge, or fence along a tile edge (0..3).

        Args:
            tile_x: Tile X.
            tile_y: Tile Y.
            edge: Tile edge 0..3.
            z: Optional world Z.
        """
        params: dict[str, Any] = {"tile_x": tile_x, "tile_y": tile_y, "edge": edge}
        if z is not None:
            params["z"] = z
        return _dump(client.call_model(ActionOutcome, "remove_wall", params))

    def set_staff_costume(staff_id: int, costume: int) -> str:
        """Change an entertainer's costume index.

        Args:
            staff_id: Staff entity ID.
            costume: Peep animation costume index.
        """
        return _dump(
            client.call_model(ActionOutcome, "set_staff_costume", {"staff_id": staff_id, "costume": costume})
        )

    def set_staff_name(staff_id: int, name: str) -> str:
        """Rename a staff member.

        Args:
            staff_id: Staff entity ID.
            name: New staff name.
        """
        return _dump(
            client.call_model(ActionOutcome, "set_staff_name", {"staff_id": staff_id, "name": name})
        )

    def place_banner(
        tile_x: int,
        tile_y: int,
        direction: int = 0,
        z: int | None = None,
        object_index: int | None = None,
        primary_colour: int = 0,
        text: str | None = None,
        no_entry: bool = False,
    ) -> str:
        """Place a footpath banner/sign with optional text or no_entry=True (Do Not Enter sign for ride exit paths).

        Args:
            tile_x: Footpath tile X.
            tile_y: Footpath tile Y.
            direction: Edge direction 0..3.
            z: Optional world Z.
            object_index: Optional banner object index.
            primary_colour: Banner color 0..31.
            text: Optional banner sign text.
            no_entry: Mark banner as Do Not Enter (default False).
        """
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
        return _dump(client.call_model(ActionOutcome, "place_banner", params))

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

    def list_available_scenery(
        object_type: str = "small_scenery", invented_only: bool = True, limit: int = 100
    ) -> str:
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

    def place_small_scenery(
        object_index: int,
        tile_x: int,
        tile_y: int,
        z: int | None = None,
        quadrant: int = 0,
        direction: int = 0,
        primary_colour: int = 0,
        secondary_colour: int = 0,
        query_only: bool = False,
    ) -> str:
        """Place a small scenery item (tree, flower bed, bush, statue, fountain) on a tile.

        Args:
            object_index: Scenery object index from list_available_scenery.
            tile_x: Tile X.
            tile_y: Tile Y.
            z: Optional world Z.
            quadrant: Tile quadrant 0..3.
            direction: Rotation 0..3.
            primary_colour: Primary colour index 0..31.
            secondary_colour: Secondary colour index 0..31.
            query_only: If True, validate without placing.
        """
        params: dict[str, Any] = {
            "object_index": object_index,
            "tile_x": tile_x,
            "tile_y": tile_y,
            "quadrant": quadrant,
            "direction": direction,
            "primary_colour": primary_colour,
            "secondary_colour": secondary_colour,
            "query_only": query_only,
        }
        if z is not None:
            params["z"] = z
        return _dump(client.call_model(ActionOutcome, "place_small_scenery", params))

    def place_scenery_batch(items_json: str) -> str:
        """Place up to 64 small scenery items in one call (pass a JSON array of {object_index, tile_x, tile_y, ...}).

        Args:
            items_json: JSON list string of small scenery item specs.
        """
        items = json.loads(items_json)
        return _dump(client.call_model(SceneryBatchResult, "place_scenery_batch", {"items": items}))

    def place_large_scenery(
        object_index: int,
        tile_x: int,
        tile_y: int,
        direction: int = 0,
        z: int | None = None,
        primary_colour: int = 0,
        secondary_colour: int = 0,
        query_only: bool = False,
    ) -> str:
        """Place a multi-tile large scenery structure or statue.

        Args:
            object_index: Large scenery index from list_available_scenery(object_type='large_scenery').
            tile_x: Tile X.
            tile_y: Tile Y.
            direction: Rotation 0..3.
            z: Optional world Z.
            primary_colour: Primary colour index.
            secondary_colour: Secondary colour index.
            query_only: If True, validate without placing.
        """
        params: dict[str, Any] = {
            "object_index": object_index,
            "tile_x": tile_x,
            "tile_y": tile_y,
            "direction": direction,
            "primary_colour": primary_colour,
            "secondary_colour": secondary_colour,
            "query_only": query_only,
        }
        if z is not None:
            params["z"] = z
        return _dump(client.call_model(ActionOutcome, "place_large_scenery", params))

    def place_wall(
        object_index: int,
        tile_x: int,
        tile_y: int,
        edge: int,
        z: int | None = None,
        primary_colour: int = 0,
        secondary_colour: int = 0,
        query_only: bool = False,
    ) -> str:
        """Place a fence, hedge, or wall along a tile edge (0..3).

        Args:
            object_index: Wall index from list_available_scenery(object_type='wall').
            tile_x: Tile X.
            tile_y: Tile Y.
            edge: Tile edge 0..3.
            z: Optional world Z.
            primary_colour: Primary colour index.
            secondary_colour: Secondary colour index.
            query_only: If True, validate without placing.
        """
        params: dict[str, Any] = {
            "object_index": object_index,
            "tile_x": tile_x,
            "tile_y": tile_y,
            "edge": edge,
            "primary_colour": primary_colour,
            "secondary_colour": secondary_colour,
            "query_only": query_only,
        }
        if z is not None:
            params["z"] = z
        return _dump(client.call_model(ActionOutcome, "place_wall", params))

    def clear_scenery(
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        clear_small_scenery: bool = True,
        clear_large_scenery: bool = True,
        clear_footpaths: bool = False,
        clear_walls: bool = False,
        clear_path_additions: bool = False,
    ) -> str:
        """Clear trees, bushes, or other scenery from a tile rectangle (e.g. to make space for a coaster).

        Args:
            x1: Start tile X.
            y1: Start tile Y.
            x2: End tile X.
            y2: End tile Y.
            clear_small_scenery: Clear small scenery/trees (default True).
            clear_large_scenery: Clear large scenery (default True).
            clear_footpaths: Clear footpaths (default False).
            clear_walls: Clear walls/fences (default False).
            clear_path_additions: Clear benches/bins/lamps (default False).
        """
        return _dump(
            client.call_model(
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
        )

    def decorate_ride(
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
    ) -> str:
        """Properly theme a ride or park zone with flowers/shrubs, focal props, trees/theme-pack items, and alternating benches/bins/lamps/Queue TVs.

        Args:
            ride_id: Target ride ID (or omit and specify x1,y1,x2,y2).
            x1: Optional zone start X.
            y1: Optional zone start Y.
            x2: Optional zone end X.
            y2: Optional zone end Y.
            style: One of 'garden', 'forest', 'plaza', 'themed'.
            scenery_group: Optional theme pack name substring from list_scenery_groups.
            density: One of 'light', 'medium', 'lush'.
            add_path_furniture: Place benches, bins, lamps, and Queue TVs on nearby paths (default True).
            budget: Maximum budget in tenths of currency unit (default 10000).
        """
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
        return _dump(client.call_model(DecorateRideResult, "decorate_ride", params))

    def build_station_building(
        ride_id: int,
        station: int | None = None,
        enclose_booths: bool = True,
        portal_headers: bool = True,
        use_track_doors: bool = True,
        scenery_group: str | None = None,
        height_tiers: int = 2,
        budget: int | None = None,
    ) -> str:
        """Build a full enclosed architectural station depot (walls + portal headers + booth lobby + flush roof) that a ride starts inside. Omit station to house ALL stations on multi-station transport rides."""
        params: dict[str, Any] = {
            "ride_id": ride_id,
            "enclose_booths": enclose_booths,
            "portal_headers": portal_headers,
            "use_track_doors": use_track_doors,
            "height_tiers": height_tiers,
        }
        if station is not None:
            params["station"] = station
        if scenery_group is not None:
            params["scenery_group"] = scenery_group
        if budget is not None:
            params["budget"] = budget
        return json.dumps(client.call_raw("build_station_building", params), indent=2)

    def build_ride_building(
        ride_id: int,
        mode: str = "auto",
        x1: int | None = None,
        y1: int | None = None,
        x2: int | None = None,
        y2: int | None = None,
        width: int = 4,
        height: int = 4,
        station: int | None = None,
        use_track_doors: bool = True,
        scenery_group: str | None = None,
        height_tiers: int = 2,
        budget: int | None = None,
    ) -> str:
        """Build an enclosed themed building that a ride GOES THROUGH ('track_passthrough'), starts & launches out of ('station_hall'), or operates inside ('flat_ride'). Omit x1..y2 to auto-select the best section."""
        params: dict[str, Any] = {
            "ride_id": ride_id,
            "mode": mode,
            "width": width,
            "height": height,
            "use_track_doors": use_track_doors,
            "height_tiers": height_tiers,
        }
        if x1 is not None and y1 is not None and x2 is not None and y2 is not None:
            params["x1"] = x1
            params["y1"] = y1
            params["x2"] = x2
            params["y2"] = y2
        if station is not None:
            params["station"] = station
        if scenery_group is not None:
            params["scenery_group"] = scenery_group
        if budget is not None:
            params["budget"] = budget
        return json.dumps(client.call_raw("build_ride_building", params), indent=2)

    def build_themed_structure(
        kind: str,
        x1: int | None = None,
        y1: int | None = None,
        x2: int | None = None,
        y2: int | None = None,
        tile_x: int | None = None,
        tile_y: int | None = None,
        text: str | None = None,
        scenery_group: str | None = None,
        height_tiers: int | None = None,
        budget: int | None = None,
    ) -> str:
        """Build a standalone landmark_building, pavilion, gateway, or courtyard_enclosure in one call."""
        params: dict[str, Any] = {"kind": kind}
        if x1 is not None and y1 is not None and x2 is not None and y2 is not None:
            params.update({"x1": x1, "y1": y1, "x2": x2, "y2": y2})
        if tile_x is not None and tile_y is not None:
            params.update({"tile_x": tile_x, "tile_y": tile_y})
        if text is not None:
            params["text"] = text
        if scenery_group is not None:
            params["scenery_group"] = scenery_group
        if height_tiers is not None:
            params["height_tiers"] = height_tiers
        if budget is not None:
            params["budget"] = budget
        return json.dumps(client.call_raw("build_themed_structure", params), indent=2)

    def build_food_court(
        tile_x: int | None = None,
        tile_y: int | None = None,
        scenery_group: str | None = None,
        add_roofs: bool = True,
        budget: int | None = None,
    ) -> str:
        """Build a complete themed 5x5 ringed Food Court with stalls, pavilion roofs, fountain, furniture, and corner trees."""
        params: dict[str, Any] = {"add_roofs": add_roofs}
        if tile_x is not None and tile_y is not None:
            params.update({"tile_x": tile_x, "tile_y": tile_y})
        if scenery_group is not None:
            params["scenery_group"] = scenery_group
        if budget is not None:
            params["budget"] = budget
        return json.dumps(client.call_raw("build_food_court", params), indent=2)

    def build_garden_plaza(
        tile_x: int | None = None,
        tile_y: int | None = None,
        size: int = 5,
        scenery_group: str | None = None,
        budget: int | None = None,
    ) -> str:
        """Build a complete landscaped 5x5 or 7x7 Formal Garden / Oasis Plaza with hedged perimeter, fountain, flowers, and benches."""
        params: dict[str, Any] = {"size": size}
        if tile_x is not None and tile_y is not None:
            params.update({"tile_x": tile_x, "tile_y": tile_y})
        if scenery_group is not None:
            params["scenery_group"] = scenery_group
        if budget is not None:
            params["budget"] = budget
        return json.dumps(client.call_raw("build_garden_plaza", params), indent=2)

    def buy_land(x1: int, y1: int, x2: int, y2: int) -> str:
        """Purchase park land ownership for a tile rectangle.

        Args:
            x1: Start tile X.
            y1: Start tile Y.
            x2: End tile X.
            y2: End tile Y.
        """
        return _dump(
            client.call_model(ActionOutcome, "buy_land", {"x1": x1, "y1": y1, "x2": x2, "y2": y2})
        )

    def list_available_surfaces() -> str:
        """List loaded terrain surface textures (grass, sand, dirt, rock, etc.) and cliff edge styles."""
        return _dump(client.call_model(SurfaceCatalogResult, "list_available_surfaces"))

    def raise_land(x1: int, y1: int, x2: int, y2: int, selection_type: int = 4) -> str:
        """Raise terrain tiles in a rectangle by one land step (normal player landscaping action).

        Args:
            x1: Start tile X.
            y1: Start tile Y.
            x2: End tile X.
            y2: End tile Y.
            selection_type: 0..3=corner, 4=full tile (default 4).
        """
        return _dump(
            client.call_model(
                ActionOutcome,
                "raise_land",
                {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "selection_type": selection_type},
            )
        )

    def lower_land(x1: int, y1: int, x2: int, y2: int, selection_type: int = 4) -> str:
        """Lower terrain tiles in a rectangle by one land step (normal player landscaping action).

        Args:
            x1: Start tile X.
            y1: Start tile Y.
            x2: End tile X.
            y2: End tile Y.
            selection_type: 0..3=corner, 4=full tile (default 4).
        """
        return _dump(
            client.call_model(
                ActionOutcome,
                "lower_land",
                {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "selection_type": selection_type},
            )
        )

    def smooth_land(
        x1: int, y1: int, x2: int, y2: int, is_lowering: bool = False, selection_type: int = 4
    ) -> str:
        """Smooth/slope terrain tiles in a rectangle using the mountain/smoothing tool.

        Args:
            x1: Start tile X.
            y1: Start tile Y.
            x2: End tile X.
            y2: End tile Y.
            is_lowering: False to smooth upward, True to smooth downward.
            selection_type: 0..3=corner, 4=full tile.
        """
        return _dump(
            client.call_model(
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
        )

    def flatten_land(
        x1: int, y1: int, x2: int, y2: int, target_z: int | None = None
    ) -> str:
        """Level a hilly tile rectangle (up to 12x12) to uniform elevation using normal player land actions.

        Args:
            x1: Start tile X.
            y1: Start tile Y.
            x2: End tile X.
            y2: End tile Y.
            target_z: Optional target world Z (multiple of 16; defaults to median elevation).
        """
        params: dict[str, Any] = {"x1": x1, "y1": y1, "x2": x2, "y2": y2}
        if target_z is not None:
            params["target_z"] = target_z
        return _dump(client.call_model(FlattenLandOutcome, "flatten_land", params))

    def paint_surface(
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        surface_style: int | None = None,
        edge_style: int | None = None,
    ) -> str:
        """Paint terrain surface texture and/or cliff edge style over a tile rectangle.

        Args:
            x1: Start tile X.
            y1: Start tile Y.
            x2: End tile X.
            y2: End tile Y.
            surface_style: Surface style index from list_available_surfaces.
            edge_style: Edge style index from list_available_surfaces.
        """
        params: dict[str, Any] = {"x1": x1, "y1": y1, "x2": x2, "y2": y2}
        if surface_style is not None:
            params["surface_style"] = surface_style
        if edge_style is not None:
            params["edge_style"] = edge_style
        return _dump(client.call_model(ActionOutcome, "paint_surface", params))

    def raise_water(x1: int, y1: int, x2: int, y2: int) -> str:
        """Raise water level in a tile basin rectangle.

        Args:
            x1: Start tile X.
            y1: Start tile Y.
            x2: End tile X.
            y2: End tile Y.
        """
        return _dump(
            client.call_model(ActionOutcome, "raise_water", {"x1": x1, "y1": y1, "x2": x2, "y2": y2})
        )

    def lower_water(x1: int, y1: int, x2: int, y2: int) -> str:
        """Lower water level in a tile basin rectangle.

        Args:
            x1: Start tile X.
            y1: Start tile Y.
            x2: End tile X.
            y2: End tile Y.
        """
        return _dump(
            client.call_model(ActionOutcome, "lower_water", {"x1": x1, "y1": y1, "x2": x2, "y2": y2})
        )

    def fire_staff(staff_id: int) -> str:
        """Fire a staff member by entity ID.

        Args:
            staff_id: Staff entity ID.
        """
        return _dump(client.call_model(ActionOutcome, "fire_staff", {"staff_id": staff_id}))

    def set_staff_orders(staff_id: int, orders: int) -> str:
        """Set bitmask orders for a handyman (1=sweep, 2=water, 4=bins, 8=mow) or mechanic (1=inspect, 2=fix).

        Args:
            staff_id: Staff entity ID.
            orders: Orders bitmask.
        """
        return _dump(
            client.call_model(ActionOutcome, "set_staff_orders", {"staff_id": staff_id, "orders": orders})
        )

    def set_staff_patrol(
        staff_id: int, x1: int, y1: int, x2: int, y2: int, mode: str = "set"
    ) -> str:
        """Set, unset, or clear a staff member's patrol area rectangle in tile coordinates.

        Args:
            staff_id: Staff entity ID.
            x1: Start tile X.
            y1: Start tile Y.
            x2: End tile X.
            y2: End tile Y.
            mode: One of 'set', 'unset', 'clear'.
        """
        return _dump(
            client.call_model(
                ActionOutcome,
                "set_staff_patrol",
                {"staff_id": staff_id, "x1": x1, "y1": y1, "x2": x2, "y2": y2, "mode": mode},
            )
        )

    def place_footpath(
        tile_x: int,
        tile_y: int,
        is_queue: bool = False,
        z: int | None = None,
        slope_direction: int | None = None,
        query_only: bool = False,
    ) -> str:
        """Place or dry-run query a single footpath or queue tile.

        Args:
            tile_x: Tile X.
            tile_y: Tile Y.
            is_queue: True for ride queue line, False for normal footpath.
            z: Optional world Z (defaults to tile surface Z).
            slope_direction: Optional slope direction 0..3.
            query_only: If True, validate without placing.
        """
        params: dict[str, Any] = {
            "tile_x": tile_x,
            "tile_y": tile_y,
            "is_queue": is_queue,
            "query_only": query_only,
        }
        if z is not None:
            params["z"] = z
        if slope_direction is not None:
            params["slope_direction"] = slope_direction
        return _dump(client.call_model(ActionOutcome, "place_footpath", params))

    def place_footpath_line(
        start_tile_x: int,
        start_tile_y: int,
        end_tile_x: int,
        end_tile_y: int,
        is_queue: bool = False,
    ) -> str:
        """Place a straight or L-shaped line of footpath or queue tiles between two tiles.

        Args:
            start_tile_x: Starting tile X.
            start_tile_y: Starting tile Y.
            end_tile_x: Ending tile X.
            end_tile_y: Ending tile Y.
            is_queue: True for queue path, False for normal footpath.
        """
        return _dump(
            client.call_model(
                FootpathLineResult,
                "place_footpath_line",
                {
                    "start_tile_x": start_tile_x,
                    "start_tile_y": start_tile_y,
                    "end_tile_x": end_tile_x,
                    "end_tile_y": end_tile_y,
                    "is_queue": is_queue,
                },
            )
        )

    def place_footpath_addition(
        tile_x: int, tile_y: int, object_index: int, z: int | None = None
    ) -> str:
        """Place a bench, litter bin, lamp, or queue TV on an existing footpath tile.

        Args:
            tile_x: Tile X.
            tile_y: Tile Y.
            object_index: Addition index from list_available_paths.
            z: Optional world Z.
        """
        params: dict[str, Any] = {
            "tile_x": tile_x,
            "tile_y": tile_y,
            "object_index": object_index,
        }
        if z is not None:
            params["z"] = z
        return _dump(client.call_model(ActionOutcome, "place_footpath_addition", params))

    def list_staff() -> str:
        """List all hired staff members, roles, positions, orders, and patrol coverage."""
        data = client.call_raw("list_staff")
        staff = [StaffMemberInfo.model_validate(s).model_dump() for s in data.get("staff", [])]
        return json.dumps({"staff": staff}, indent=2)

    def hire_staff(
        staff_type: str,
        tile_x: int | None = None,
        tile_y: int | None = None,
    ) -> str:
        """Hire a handyman, mechanic, security guard, or entertainer and optionally place them at a tile.

        Args:
            staff_type: One of handyman, mechanic, security, entertainer.
            tile_x: Optional placement tile X.
            tile_y: Optional placement tile Y.
        """
        params: dict[str, Any] = {"staff_type": staff_type}
        if tile_x is not None and tile_y is not None:
            params["tile_x"] = tile_x
            params["tile_y"] = tile_y
        return _dump(client.call_model(ActionOutcome, "hire_staff", params))

    def get_guest_summary() -> str:
        """Get aggregate guest mood/needs metrics, lost guest count, litter count, and top 15 guest thoughts."""
        return _dump(client.call_model(GuestSummaryResult, "get_guest_summary"))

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
        return _dump(
            client.call_model(StepSimulationResult, "step_simulation", params, timeout=120.0)
        )

    def raw_query_action(action: str, args_json: str) -> str:
        """Dry-run any raw OpenRCT2 Plugin API GameAction without mutating state.

        Args:
            action: OpenRCT2 ActionType name (e.g. 'smallsceneryplace').
            args_json: JSON object string of raw OpenRCT2 action arguments.
        """
        args = json.loads(args_json)
        return _dump(
            client.call_model(ActionOutcome, "query_action", {"action": action, "args": args})
        )

    def raw_execute_action(action: str, args_json: str) -> str:
        """Execute any raw OpenRCT2 Plugin API GameAction directly.

        Args:
            action: OpenRCT2 ActionType name (e.g. 'smallsceneryplace').
            args_json: JSON object string of raw OpenRCT2 action arguments.
        """
        args = json.loads(args_json)
        return _dump(
            client.call_model(ActionOutcome, "execute_action", {"action": action, "args": args})
        )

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
        get_map_overview,
        get_map_region,
        find_buildable_area,
        get_path_connections,
        list_available_rides,
        get_ride_track_parts,
        list_available_paths,
        list_scenery_groups,
        list_rides,
        get_ride_details,
        build_stall,
        build_flat_ride,
        set_ride_status,
        set_ride_price,
        set_ride_appearance,
        set_ride_setting,
        set_ride_vehicles,
        set_ride_name,
        set_track_brake_speed,
        set_ride_colour_scheme,
        get_valid_booth_slots,
        remove_ride_entrance_exit,
        build_queue_line,
        place_maze_tile,
        carve_maze_path,
        demolish_ride,
        build_coaster,
        place_track_sequence,
        list_available_scenery,
        place_small_scenery,
        place_scenery_batch,
        place_large_scenery,
        place_wall,
        clear_scenery,
        remove_small_scenery,
        remove_large_scenery,
        remove_wall,
        decorate_ride,
        build_station_building,
        build_ride_building,
        build_themed_structure,
        build_food_court,
        build_garden_plaza,
        buy_land,
        buy_construction_rights,
        list_available_surfaces,
        raise_land,
        lower_land,
        smooth_land,
        flatten_land,
        paint_surface,
        raise_water,
        lower_water,
        place_footpath,
        place_footpath_line,
        place_footpath_addition,
        remove_footpath_addition,
        place_banner,
        remove_banner,
        set_park_name,
        list_staff,
        hire_staff,
        fire_staff,
        set_staff_orders,
        set_staff_patrol,
        set_staff_costume,
        set_staff_name,
        get_guest_summary,
        get_events,
        capture_view,
        step_simulation,
        raw_query_action,
        raw_execute_action,
    ]


def build_mcp_server_config(
    *,
    host: str = "127.0.0.1",
    port: int = 9876,
    user_data_path: str | Path | None = None,
    bridge_dir: str | Path | None = None,
    name: str = "openrct2",
    enabled_tools: list[str] | None = None,
    disabled_tools: list[str] | None = None,
) -> Any:
    """Create a `google.antigravity.types.McpStdioServer` pointing at `rct-agent-bridge/dist/mcp/index.js`.

    Raises ImportError with install guidance if `google-antigravity` is not installed.
    """
    try:
        from google.antigravity import types as agy_types
    except ImportError as exc:
        raise ImportError(
            "google-antigravity is required for build_mcp_server_config(). "
            "Install with `uv sync --extra agy` or `pip install google-antigravity`."
        ) from exc

    resolved_bridge = (
        Path(bridge_dir)
        if bridge_dir is not None
        else Path(__file__).resolve().parents[3] / "rct-agent-bridge"
    )
    mcp_entry = resolved_bridge / "dist" / "mcp" / "index.js"
    args = [str(mcp_entry), "--host", host, "--port", str(port)]
    if user_data_path is not None:
        args.extend(["--user-data-path", str(user_data_path)])

    kwargs: dict[str, Any] = {
        "name": name,
        "command": "node",
        "args": args,
    }
    if enabled_tools is not None:
        kwargs["enabled_tools"] = enabled_tools
    if disabled_tools is not None:
        kwargs["disabled_tools"] = disabled_tools

    return agy_types.McpStdioServer(**kwargs)

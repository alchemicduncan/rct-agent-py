from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from ..client import OpenRCT2Client
from ..models import (
    ActionOutcome,
    DecorateRideResult,
    SceneryBatchResult,
)
from ._common import dump_model as _dump


def build_scenery_tools(client: OpenRCT2Client) -> list[Callable[..., str]]:
    """Build scenery tool callables bound to `client`."""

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

    return [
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
    ]

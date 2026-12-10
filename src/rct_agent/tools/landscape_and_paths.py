from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..client import OpenRCT2Client
from ..models import (
    ActionOutcome,
    FlattenLandOutcome,
    FootpathLineResult,
)
from ._common import dump_model as _dump


def build_landscape_and_paths_tools(client: OpenRCT2Client) -> list[Callable[..., str]]:
    """Build landscape and paths tool callables bound to `client`."""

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

    def smooth_land(x1: int, y1: int, x2: int, y2: int, is_lowering: bool = False, selection_type: int = 4) -> str:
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

    def flatten_land(x1: int, y1: int, x2: int, y2: int, target_z: int | None = None) -> str:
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
        return _dump(client.call_model(ActionOutcome, "raise_water", {"x1": x1, "y1": y1, "x2": x2, "y2": y2}))

    def lower_water(x1: int, y1: int, x2: int, y2: int) -> str:
        """Lower water level in a tile basin rectangle.

        Args:
            x1: Start tile X.
            y1: Start tile Y.
            x2: End tile X.
            y2: End tile Y.
        """
        return _dump(client.call_model(ActionOutcome, "lower_water", {"x1": x1, "y1": y1, "x2": x2, "y2": y2}))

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

    def place_footpath_addition(tile_x: int, tile_y: int, object_index: int, z: int | None = None) -> str:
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

    return [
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
    ]

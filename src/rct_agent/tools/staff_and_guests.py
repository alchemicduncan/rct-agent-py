from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from ..client import OpenRCT2Client
from ..models import (
    ActionOutcome,
    GuestSummaryResult,
    StaffMemberInfo,
)
from ._common import dump_model as _dump


def build_staff_and_guests_tools(client: OpenRCT2Client) -> list[Callable[..., str]]:
    """Build staff and guests tool callables bound to `client`."""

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
        return _dump(client.call_model(ActionOutcome, "set_staff_orders", {"staff_id": staff_id, "orders": orders}))

    def set_staff_patrol(staff_id: int, x1: int, y1: int, x2: int, y2: int, mode: str = "set") -> str:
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

    def set_staff_costume(staff_id: int, costume: int) -> str:
        """Change an entertainer's costume index.

        Args:
            staff_id: Staff entity ID.
            costume: Peep animation costume index.
        """
        return _dump(client.call_model(ActionOutcome, "set_staff_costume", {"staff_id": staff_id, "costume": costume}))

    def set_staff_name(staff_id: int, name: str) -> str:
        """Rename a staff member.

        Args:
            staff_id: Staff entity ID.
            name: New staff name.
        """
        return _dump(client.call_model(ActionOutcome, "set_staff_name", {"staff_id": staff_id, "name": name}))

    def get_guest_summary() -> str:
        """Get aggregate guest mood/needs metrics, lost guest count, litter count, and top 15 guest thoughts."""
        return _dump(client.call_model(GuestSummaryResult, "get_guest_summary"))

    return [
        list_staff,
        hire_staff,
        fire_staff,
        set_staff_orders,
        set_staff_patrol,
        set_staff_costume,
        set_staff_name,
        get_guest_summary,
    ]

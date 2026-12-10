from __future__ import annotations

from collections.abc import Callable

from ..client import OpenRCT2Client
from .landscape_and_paths import build_landscape_and_paths_tools
from .park import build_park_tools
from .rides import build_rides_tools
from .scenery import build_scenery_tools
from .staff_and_guests import build_staff_and_guests_tools


def build_all_tools(client: OpenRCT2Client) -> list[Callable[..., str]]:
    """Compose all domain tool builders into the full AGY SDK tool list."""
    return [
        *build_park_tools(client),
        *build_rides_tools(client),
        *build_scenery_tools(client),
        *build_landscape_and_paths_tools(client),
        *build_staff_and_guests_tools(client),
    ]


__all__ = [
    "build_all_tools",
    "build_landscape_and_paths_tools",
    "build_park_tools",
    "build_rides_tools",
    "build_scenery_tools",
    "build_staff_and_guests_tools",
]

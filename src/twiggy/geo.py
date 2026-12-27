"""Distance and delivery-time maths. ETA = prep_minutes + travel_minutes (brief, M2)."""
from __future__ import annotations

import math

from .config import get_settings

_EARTH_KM = 6371.0088


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi, dlmb = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * _EARTH_KM * math.asin(math.sqrt(a))


def travel_minutes(distance_km: float) -> int:
    """Road distance (straight line * road_factor) at an average courier speed, rounded up, with a floor."""
    s = get_settings()
    minutes = math.ceil(distance_km * s.road_factor / s.travel_speed_kmph * 60)
    return max(s.min_travel_minutes, minutes)

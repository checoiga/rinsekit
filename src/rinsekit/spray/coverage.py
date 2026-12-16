"""Spray footprint and nozzle layout on a manifold bar."""

from __future__ import annotations

import math
from dataclasses import dataclass


def spray_width(distance_m: float, spray_angle_deg: float, tilt_deg: float = 0.0) -> float:
    """Width of the spray footprint at a stand-off distance.

    distance_m is measured perpendicular to the part surface. A nozzle tilted
    by tilt_deg travels a longer path, distance / cos(tilt).
    """
    if distance_m <= 0:
        raise ValueError("Distance must be positive")
    path = distance_m / math.cos(math.radians(tilt_deg))
    return 2.0 * path * math.tan(math.radians(spray_angle_deg) / 2.0)


@dataclass
class BarLayout:
    nozzle_count: int
    spacing_m: float
    footprint_width_m: float
    overlap_fraction: float


def layout_bar(
    coverage_m: float,
    distance_m: float,
    spray_angle_deg: float,
    overlap: float = 0.3,
    tilt_deg: float = 0.0,
) -> BarLayout:
    """Number of nozzles and spacing to cover coverage_m with a given overlap.

    overlap is the fraction of each footprint shared with its neighbour;
    0.25–0.33 gives an even pattern for flat fans.
    """
    if not 0 <= overlap < 1:
        raise ValueError("Overlap must be in [0, 1)")
    width = spray_width(distance_m, spray_angle_deg, tilt_deg)
    if width <= 0:
        raise ValueError("A solid stream has no width; use a rotating or oscillating bar")
    if coverage_m <= width:
        return BarLayout(1, 0.0, width, 0.0)
    max_spacing = width * (1.0 - overlap)
    count = math.ceil((coverage_m - width) / max_spacing) + 1
    spacing = (coverage_m - width) / (count - 1)
    actual_overlap = 1.0 - spacing / width
    return BarLayout(count, spacing, width, actual_overlap)

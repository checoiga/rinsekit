"""Spray coverage inside a cavity (a pocket, cup or recess in the part).

The cavity is analysed in a 2D section through its axis: an opening of width
W in the part face and a depth h, with straight walls and a flat bottom. The
nozzle sits at a stand-off s from the part face.

Rays travel in straight lines. A ray with angle β from the face normal
(positive = aimed downstream) that enters the opening at x0 reaches

* the bottom at x = x0 + h·tan β
* the downstream wall (x = +W/2) at depth z = (W/2 − x0) / tan β, if β > 0
* the upstream wall (x = −W/2) at depth z = (W/2 + x0) / |tan β|, if β < 0

In the travel plane the part moves past the nozzle, so every entry point x0
across the opening is used. In the plane along the bar, overlapping nozzles
supply entry points across the opening too. Both planes are therefore handled
the same way: a set of ray angles (the spray spread around its tilt) and every
entry point.

A rectangular section is convex, so a ray that enters the opening reaches its
target point without hitting anything else first.

A ray that only grazes a surface does little: a hit counts only if the angle
between the ray and the surface normal is at most max_incidence_deg (75° by
default).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

SURFACES = ("upstream wall", "bottom", "downstream wall")


@dataclass
class Cavity:
    width_m: float
    depth_m: float

    def __post_init__(self) -> None:
        if self.width_m <= 0 or self.depth_m <= 0:
            raise ValueError("Cavity width and depth must be positive")

    @property
    def max_tilt_full_wall_deg(self) -> float:
        """Largest tilt that still reaches a wall down to the bottom corner."""
        return math.degrees(math.atan(self.width_m / self.depth_m))


@dataclass
class Spray:
    """A spray seen in the section plane."""

    tilt_deg: float  # aim angle from the face normal, + = downstream
    spread_deg: float  # full spread of rays in this plane
    standoff_m: float  # nozzle to part face, along the normal
    label: str = ""

    def angles(self, samples: int = 41) -> list[float]:
        if self.spread_deg <= 0 or samples < 2:
            return [self.tilt_deg]
        half = self.spread_deg / 2.0
        step = self.spread_deg / (samples - 1)
        return [self.tilt_deg - half + i * step for i in range(samples)]


@dataclass
class PointHit:
    reached: bool
    path_m: float = math.inf  # shortest nozzle-to-point path among reaching rays
    incidence_deg: float = math.nan  # angle between that ray and the surface normal
    spray_index: int = -1


@dataclass
class SurfaceResult:
    surface: str
    points: list[PointHit]

    @property
    def coverage(self) -> float:
        return sum(p.reached for p in self.points) / len(self.points)

    @property
    def worst_path_m(self) -> float:
        """Longest of the shortest paths, over reached points."""
        paths = [p.path_m for p in self.points if p.reached]
        return max(paths) if paths else math.inf

    @property
    def worst_point(self) -> PointHit | None:
        reached = [p for p in self.points if p.reached]
        return max(reached, key=lambda p: p.path_m) if reached else None

    @property
    def mean_incidence_deg(self) -> float:
        vals = [p.incidence_deg for p in self.points if p.reached]
        return sum(vals) / len(vals) if vals else math.nan


def _hit_bottom(cav: Cavity, x: float, beta: float, standoff: float) -> tuple[bool, float]:
    x0 = x - cav.depth_m * math.tan(beta)
    if -cav.width_m / 2 <= x0 <= cav.width_m / 2:
        return True, (standoff + cav.depth_m) / math.cos(beta)
    return False, math.inf


def _hit_wall(cav: Cavity, z: float, beta: float, standoff: float, side: int) -> tuple[bool, float]:
    """side = +1 downstream wall, −1 upstream wall."""
    t = math.tan(beta) * side
    if t <= 1e-12:
        return False, math.inf
    x0_from_wall = z * t  # horizontal distance travelled inside the cavity
    if x0_from_wall <= cav.width_m:
        return True, (standoff + z) / math.cos(beta)
    return False, math.inf


def analyse(
    cav: Cavity,
    sprays: list[Spray],
    points: int = 101,
    ray_samples: int = 41,
    max_incidence_deg: float = 75.0,
) -> dict[str, SurfaceResult]:
    """Coverage of each surface of the section by a set of sprays."""
    if not sprays:
        raise ValueError("At least one spray is required")
    if any(abs(s.tilt_deg) + s.spread_deg / 2 >= 90 for s in sprays):
        raise ValueError("Rays must point toward the part (|angle| < 90°)")

    results: dict[str, SurfaceResult] = {}
    for surface in SURFACES:
        hits: list[PointHit] = []
        for i in range(points):
            f = i / (points - 1)
            best = PointHit(False)
            for si, spray in enumerate(sprays):
                for ang in spray.angles(ray_samples):
                    beta = math.radians(ang)
                    if surface == "bottom":
                        x = -cav.width_m / 2 + f * cav.width_m
                        ok, path = _hit_bottom(cav, x, beta, spray.standoff_m)
                        incidence = abs(ang)
                    else:
                        z = f * cav.depth_m
                        side = 1 if surface == "downstream wall" else -1
                        ok, path = _hit_wall(cav, z, beta, spray.standoff_m, side)
                        incidence = 90.0 - abs(ang)
                    if ok and incidence <= max_incidence_deg and path < best.path_m:
                        best = PointHit(True, path, incidence, si)
            hits.append(best)
        results[surface] = SurfaceResult(surface, hits)
    return results


def suggest_tilts(cav: Cavity) -> tuple[float, float]:
    """A pair of tilts (±β) that reaches both walls to the bottom with a
    reasonably steep hit: 70 % of the largest full-wall tilt."""
    beta = 0.7 * cav.max_tilt_full_wall_deg
    return (-beta, beta)

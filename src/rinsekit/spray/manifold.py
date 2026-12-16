"""Spray bar (manifold) sizing.

A spray bar is a pipe with N nozzles at equal spacing, fed at one end or in
the middle. Along the bar the flow drops at every nozzle, so two effects
change the pressure each nozzle sees:

* friction in each pipe segment (Darcy-Weisbach) lowers it towards the far end;
* the velocity falls after each outlet, and part of that velocity head comes
  back as static pressure ("pressure regain"), raising it towards the far end.

If the bar is too narrow, friction wins and the nozzles near the inlet spray
more than the far ones; the rinse is uneven. This module solves the bar
nozzle by nozzle (each nozzle obeys Q = K·√p at its own pressure) and picks
the smallest standard pipe that keeps the flow variation within a limit.

Method: march from the dead end towards the inlet. Choose the pressure at the
last nozzle, compute its flow, add friction and remove regain segment by
segment back to the inlet; adjust the last-nozzle pressure until the mean
nozzle flow equals the design flow.

Assumptions: the regain coefficient (default 0.5 of the velocity-head
change) is a typical value for dividing-flow manifolds; outlets are short
nipples, not long branches; the bar is horizontal or its elevation change is
small compared with the nozzle pressure.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from rinsekit.hydraulics.pipes import Pipe
from rinsekit.units import PA_PER_BAR, WATER_DENSITY, lpm_to_m3s

# Internal diameters in mm of steel / stainless pipe, by nominal size.
PIPE_ID_MM = {
    "40": {'1/4"': 9.2, '3/8"': 12.5, '1/2"': 15.8, '3/4"': 20.9, '1"': 26.6, '1 1/4"': 35.1,
           '1 1/2"': 40.9, '2"': 52.5, '2 1/2"': 62.7, '3"': 77.9},
    "80": {'1/4"': 7.7, '3/8"': 10.7, '1/2"': 13.9, '3/4"': 18.8, '1"': 24.3, '1 1/4"': 32.5,
           '1 1/2"': 38.1, '2"': 49.3, '2 1/2"': 59.0, '3"': 73.7},
}


@dataclass
class ManifoldResult:
    diameter_mm: float
    nominal: str | None
    feed: str
    nozzle_flows_lpm: list[float]
    nozzle_pressures_bar: list[float]
    inlet_pressure_bar: float
    inlet_flow_lpm: float
    inlet_velocity_m_s: float
    warnings: list[str] = field(default_factory=list)

    @property
    def flow_variation(self) -> float:
        """(max − min) / mean of the nozzle flows."""
        q = self.nozzle_flows_lpm
        return (max(q) - min(q)) / (sum(q) / len(q))

    @property
    def pressure_drop_bar(self) -> float:
        """Inlet pressure minus the lowest nozzle pressure."""
        return self.inlet_pressure_bar - min(self.nozzle_pressures_bar)


def _velocity(flow_lpm: float, d_mm: float) -> float:
    return lpm_to_m3s(flow_lpm) / (math.pi * (d_mm / 1000) ** 2 / 4)


def _march(k: float, n: int, spacing_m: float, d_mm: float, p_last: float,
           material: str, regain: float) -> tuple[list[float], list[float], float]:
    """Pressures and flows from the dead end (index n−1) back to the inlet (index 0).
    Returns (pressures, flows, inlet pressure)."""
    seg = Pipe(spacing_m, d_mm, material)
    half_rho = WATER_DENSITY / 2 / PA_PER_BAR
    p = [0.0] * n
    q = [0.0] * n
    p[n - 1] = p_last
    q[n - 1] = k * math.sqrt(max(p_last, 0.0))
    downstream = 0.0  # flow in the segment beyond node i+1
    for i in range(n - 2, -1, -1):
        through = sum(q[i + 1:])  # flow in segment i → i+1
        # regain at node i+1: static pressure rises by regain·ρ/2·(v_up² − v_down²)
        dp_regain = regain * half_rho * (_velocity(through, d_mm) ** 2 - _velocity(downstream, d_mm) ** 2)
        p[i] = p[i + 1] - dp_regain + seg.loss_bar(through)
        q[i] = k * math.sqrt(max(p[i], 0.0))
        downstream = through
    return p, q, p[0]


def solve(
    k: float,
    count: int,
    spacing_m: float,
    diameter_mm: float,
    mean_flow_lpm: float,
    feed: str = "end",
    material: str = "stainless",
    regain: float = 0.5,
) -> ManifoldResult:
    """Nozzle flows and pressures on a bar whose mean nozzle flow is mean_flow_lpm.

    k: nozzle flow coefficient in L/min per √bar.
    feed: "end" (one end) or "center" (the inlet in the middle).
    """
    if count < 1 or spacing_m < 0 or diameter_mm <= 0 or mean_flow_lpm <= 0 or k <= 0:
        raise ValueError("Count, diameter, flow and K must be positive")
    if feed not in ("end", "center"):
        raise ValueError("feed must be 'end' or 'center'")
    if count == 1 or spacing_m == 0:
        p = (mean_flow_lpm / k) ** 2
        return ManifoldResult(diameter_mm, None, feed, [mean_flow_lpm] * count, [p] * count, p,
                              mean_flow_lpm * count, _velocity(mean_flow_lpm * count, diameter_mm))

    # A centre-fed bar behaves as two end-fed halves sharing the middle nozzle (if odd).
    n = math.ceil(count / 2) if feed == "center" else count

    def mean_q(p_last: float) -> float:
        _, q, _ = _march(k, n, spacing_m, diameter_mm, p_last, material, regain)
        return sum(q) / n

    target = mean_flow_lpm
    lo, hi = 0.0, (target / k) ** 2
    while mean_q(hi) < target:
        hi *= 2
        if hi > 1e5:
            raise ValueError("The bar cannot carry this flow: use a larger diameter")
    for _ in range(80):
        mid = (lo + hi) / 2
        if mean_q(mid) < target:
            lo = mid
        else:
            hi = mid
    p, q, p_in = _march(k, n, spacing_m, diameter_mm, hi, material, regain)

    if feed == "center":
        # half nozzles are listed inlet→end; mirror for the other side
        if count % 2:  # odd: node 0 is the shared middle nozzle
            flows = list(reversed(q[1:])) + q
            pressures = list(reversed(p[1:])) + p
        else:
            flows = list(reversed(q)) + q
            pressures = list(reversed(p)) + p
    else:
        flows, pressures = q, p
    inlet_flow = sum(flows)
    warns = []
    v_in = _velocity(inlet_flow / (2 if feed == "center" else 1), diameter_mm)
    return ManifoldResult(diameter_mm, None, feed, flows, pressures, p_in, inlet_flow, v_in, warns)


def size(
    k: float,
    count: int,
    spacing_m: float,
    mean_flow_lpm: float,
    feed: str = "end",
    schedule: str = "40",
    material: str = "stainless",
    max_variation: float = 0.05,
    max_velocity_m_s: float = 5.0,
    min_nominal: str = '1/2"',
) -> ManifoldResult:
    """Smallest standard pipe whose nozzle-flow variation and inlet velocity
    stay within the limits.

    min_nominal: smallest size accepted for mechanical reasons. A long bar of
    small pipe sags and vibrates (worse when it oscillates) and leaves little
    wall to thread nozzle ports; 1/2" is a practical minimum for bars around
    a metre long.
    """
    if schedule not in PIPE_ID_MM:
        raise ValueError(f"Schedule must be one of {sorted(PIPE_ID_MM)}")
    sizes = list(PIPE_ID_MM[schedule].items())
    names = [n for n, _ in sizes]
    if min_nominal not in names:
        raise ValueError(f"min_nominal must be one of {names}")
    last = None
    for nominal, d in sizes[names.index(min_nominal):]:
        try:
            r = solve(k, count, spacing_m, d, mean_flow_lpm, feed, material)
        except ValueError:
            continue
        r.nominal = nominal
        last = r
        if r.flow_variation <= max_variation and r.inlet_velocity_m_s <= max_velocity_m_s:
            return r
    if last is None:
        raise ValueError("No pipe in the table can carry this flow")
    last.warnings.append(
        f"Even {last.nominal} leaves {last.flow_variation:.0%} flow variation: feed the bar in the centre "
        "or at both ends, or split it."
    )
    return last

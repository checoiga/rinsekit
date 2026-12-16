"""Search for the smallest pump: vary where the pipes go and how many there are.

The rinse designer already tries every nozzle line, spray angle, tip size and
pressure for one bar position. This module wraps it in an outer search over
what the designer keeps fixed:

- distance from the pipes to the nearest face (continuous),
- rigid pipes per side,
- jet directions (bars),

and keeps the layout with the least pump shaft power that still meets every
rule of the brief (dose, impact window, overspray, pocket, pump pressure).

Method (multi-start): the distance range is cut into zones. In each zone,
random starts (Monte Carlo) pick a starting point, then a compass search walks
downhill: one step each way on every variable, move to the best, halve the
step when nothing improves. It is gradient descent without derivatives, needed
because the power jumps in steps (discrete tip sizes and nozzle counts). Each
zone ends on its own local minimum; the best of all zones is the answer. It finds good local
optima, not a proof of the global one: run it again with another seed or more
evaluations to check.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field, replace

from ..catalogs import choose
from . import designer


@dataclass
class Point:
    distance_m: float
    pipes: int
    bars: int

    def key(self) -> tuple:
        return (round(self.distance_m, 3), self.pipes, self.bars)


@dataclass
class Trial:
    point: Point
    shaft_kw: float              # inf when nothing passes
    option: designer.Option | None
    design: designer.Design | None
    reason: str = ""

    pumps: int = 1               # pumps that share the flow (one per pipe when asked)

    @property
    def ok(self) -> bool:
        return self.option is not None

    @property
    def score(self) -> float:
        """What the search minimises: the shaft power of each pump. With one
        pump for all pipes that is the total; with one pump per pipe it is the
        size of each pump, so more pipes with smaller pumps can win."""
        return self.shaft_kw / self.pumps


@dataclass
class ZoneResult:
    lo_m: float
    hi_m: float
    best: Trial | None
    evaluations: int
    history: list[float] = field(default_factory=list)  # best kW after each improvement


@dataclass
class SearchResult:
    brief: designer.Brief
    zones: list[ZoneResult]
    best: Trial | None
    evaluations: int
    seed: int


def shaft_kw(brief: designer.Brief, o: designer.Option) -> float:
    """Shaft power of the pump at the duty asked of the supplier (flow and pressure + margin)."""
    return o.result.hydraulic_kw * (1 + brief.margin) ** 2 / brief.pump_efficiency


def evaluate(brief: designer.Brief, p: Point) -> Trial:
    b = replace(brief, distance_min_m=p.distance_m, distance_max_m=None,
                pipes_per_side=p.pipes, max_bars=p.bars)
    try:
        d = designer.design(b)
    except ValueError as e:  # geometry the designer refuses
        return Trial(p, math.inf, None, None, str(e))
    passing = [o for o in d.options if o.passes]
    if d.best is not None and d.best not in passing:
        passing.append(d.best)
    if not passing:
        why = d.options[0].reasons[0] if d.options and d.options[0].reasons else "no layout meets the rules"
        return Trial(p, math.inf, None, d, why)
    o = min(passing, key=lambda x: (round(shaft_kw(b, x), 4), x.nozzle_count))  # same pipes for every option
    d.best = o  # the report and the diagram show the least-power layout
    n = designer.pump_duty(d)[0]
    return Trial(p, shaft_kw(b, o), o, d, pumps=n)


def search(brief: designer.Brief, distance_range: tuple[float, float] = (0.08, 0.35),
           zones: int = 3, starts: int = 3, steps: int = 10, max_pipes: int = 4, min_step_m: float = 0.005,
           seed: int = 1, progress=None) -> SearchResult:
    """Multi-start: random starts in each zone, then compass-search descent.
    At most zones × (starts + steps) designer runs, roughly one second each."""
    lo, hi = distance_range
    if not 0 < lo < hi:
        raise ValueError("distance range must be 0 < low < high")
    if zones < 1 or starts < 1 or steps < 0:
        raise ValueError("zones and starts must be at least 1")
    max_pipes = max(1, min(max_pipes, 4))
    rng = random.Random(seed)
    cache: dict[tuple, Trial] = {}
    count = 0

    def run(p: Point) -> Trial:
        nonlocal count
        k = p.key()
        if k not in cache:
            cache[k] = evaluate(brief, p)
            count += 1
            if progress:
                progress(count, cache[k])
        return cache[k]

    bars_lo, bars_hi = brief.sides, max(brief.sides, brief.max_bars)  # the brief's max_bars is the cap

    def legal(p: Point, a: float, b: float) -> Point:
        d = min(max(p.distance_m, a), b)
        bars = min(max(p.bars, bars_lo), bars_hi)
        pipes = min(max(p.pipes, 1), max_pipes, bars)
        return Point(round(d, 3), pipes, bars)

    out = []
    width = (hi - lo) / zones
    for z in range(zones):
        a, b = lo + z * width, lo + (z + 1) * width
        best: Trial | None = None
        hist: list[float] = []
        before = count
        for _ in range(starts):
            bars = rng.randint(bars_lo, bars_hi)
            p = legal(Point(rng.uniform(a, b), rng.randint(1, bars), bars), a, b)
            t = run(p)
            if t.ok and (best is None or t.score < best.score):
                best = t
                hist.append(t.score)
        # Local descent from the best start: compass (pattern) search, the
        # derivative-free form of gradient descent. The power jumps in steps
        # (tip sizes and nozzle counts are discrete), so its gradient is zero or
        # infinite: instead, try one step each way on every variable, move to
        # the best that lowers the power, and halve the distance step when none
        # does. Stops when the step is below min_step_m or the budget runs out.
        if best is not None:
            h = width / 4
            used = 0
            while h >= min_step_m and used < steps:
                c = best.point
                moves = [Point(c.distance_m + h, c.pipes, c.bars), Point(c.distance_m - h, c.pipes, c.bars),
                         Point(c.distance_m, c.pipes + 1, c.bars), Point(c.distance_m, c.pipes - 1, c.bars),
                         Point(c.distance_m, c.pipes, c.bars + 1), Point(c.distance_m, c.pipes, c.bars - 1)]
                better = None
                for mv in moves:
                    if used >= steps:
                        break
                    mv = legal(mv, a, b)
                    if mv.key() == c.key():
                        continue
                    fresh = mv.key() not in cache
                    t = run(mv)
                    used += fresh
                    if t.ok and t.score < (better or best).score - 1e-9:
                        better = t
                if better is not None:
                    best = better
                    hist.append(best.score)
                else:
                    h /= 2
        out.append(ZoneResult(a, b, best, count - before, hist))
    ok = [z.best for z in out if z.best is not None]
    top = min(ok, key=lambda t: (round(t.score, 4), round(t.shaft_kw, 4), t.option.nozzle_count), default=None)
    return SearchResult(brief, out, top, count, seed)


def from_dict(cfg: dict) -> dict:
    """Search settings from the [search] section of a rinse brief."""
    sc = cfg.get("search") or {}
    kw = {}
    lo, hi = sc.get("distance_from_m"), sc.get("distance_to_m")
    if lo not in (None, "") and hi not in (None, ""):
        kw["distance_range"] = (float(lo), float(hi))
    for k in ("zones", "starts", "steps", "seed", "max_pipes"):
        if sc.get(k) not in (None, ""):
            kw[k] = int(sc[k])
    return kw


def render(s: SearchResult) -> str:
    b = s.brief
    depth = b.cavity.depth_m if b.cavity else 0.0
    lines = [f"# Smallest pump search: {b.name}", "",
             f"{s.evaluations} layouts designed (seed {s.seed}). Each one tries every nozzle line, angle, tip "
             "size and pressure; the search moves the pipes and changes how many there are. "
             "Objective: least pump shaft power (of each pump, with one pump per pipe) that meets every rule.", "",
             "## Best layout in each zone", "",
             "| Pipes to nearest face | Farthest surface | Pipes × jet directions | Nozzle | Nozzle pressure | "
             "Pump duty | Shaft power | Catalog pump |",
             "|---|---|---|---|---|---|---|---|"]
    m = b.margin
    for z in s.zones:
        t = z.best
        if t is None:
            lines.append(f"| {z.lo_m * 100:.0f}–{z.hi_m * 100:.0f} cm | – | – | nothing passes | – | – | – | – |")
            continue
        npump, q, p = designer.pump_duty(t.design)
        c = choose.choose(q, p, b.pump_type)
        star = " **(best)**" if t is s.best else ""
        lines.append(
            f"| {t.point.distance_m * 100:.0f} cm (zone {z.lo_m * 100:.0f}–{z.hi_m * 100:.0f}){star} | "
            f"{(t.point.distance_m + depth) * 100:.0f} cm | {t.point.pipes} × {t.point.bars} | "
            f"{t.option.code} × {t.option.nozzle_count} | {t.option.pressure_bar:g} bar | "
            + (f"{npump} × " if npump > 1 else "") + f"{q:.0f} L/min @ {p:.1f} bar | {t.shaft_kw:.1f} kW ({t.shaft_kw / 0.7457:.1f} HP) | "
            + (f"{npump} × " if npump > 1 else "") + f"{c.label()} |")
    lines.append("")
    if s.best is None:
        lines += ["No layout in the range meets every rule. Widen the distance range, allow more pipes, "
                  "or relax a rule (pump pressure, impact window).", ""]
        return "\n".join(lines)
    worst = max((z.best.score for z in s.zones if z.best), default=s.best.score)
    each = f" ({s.best.pumps} pumps of {s.best.score:.1f} kW each)" if s.best.pumps > 1 else ""
    lines += [f"The best layout needs {s.best.shaft_kw:.1f} kW at the pump shaft{each}, "
              f"{(1 - s.best.score / worst):.0%} less than the worst zone. "
              "It is a local optimum: run again with another seed or more steps to check it holds.", "",
              "---", "", designer.render(s.best.design)]
    return "\n".join(lines)

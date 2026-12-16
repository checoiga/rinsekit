"""Design a conveyor rinse from a short brief.

Give the height to clean, the conveyor speed, the nearest and farthest
distance from the bars to the part surface and how the job is done by hand
today. The designer chooses the flat-fan nozzle (angle and size), the number
of nozzles per bar, the angle of every bar, the bar and supply pipe sizes and
the flow and pressure to ask the pump supplier for.

Design rules (all can be changed in the brief):

* Water dose per face (L/m²) at least the manual dose × dose_factor. The
  manual dose is lance flow × seconds per part / area rinsed.
* Nozzle spacing is set at the NEAREST distance, where the fans are
  narrowest, so the pattern still overlaps there (30 % by default). Farther
  surfaces get more overlap.
* Impact at the WEAKEST point of the part, on the farthest surface and on the
  bottom of a cavity: each fan falls off toward its edge (cos⁴θ: longer path,
  wider, thicker and slanted sheet; see impact.fan_impact_at_bar), the fans of
  one row add where they overlap, and the top and bottom of the part get the
  edge of one fan only. It must be at least min_impact_bar and impact_factor × the hand lance's peak
  (1 by default: a low-pressure spray does not remove soil that needs a lance's
  force). Give the lance's real tip angle.
* Useful reach: the path from a fan nozzle to the edge of its fan on the
  farthest surface ≤ max_fan_distance_m (0.5 m by default; Spraying Systems
  gives 15–20 cm as ideal for cleaning and publishes impact at 30 cm; a fan
  sheet breaks into drops farther out). 0 = no limit.
* Nozzle pressure ≥ min_nozzle_pressure_bar (10 bar by default, about 45 m/s
  of jet speed against ~25 m/s for irrigation sprays and ~150 m/s for a
  pressure washer): the momentum model alone would accept big low-pressure
  fans, but slow, large drops do not lift stuck soil.
  When an earlier wash stage does the cleaning, the rinse needs water and
  reach more than force.
* Flat fans run from 3 bar up; rotary nozzles from 10 bar, below which they
  may not spin.
* Jet energy (kJ/m²) is shown next to the manual value; it becomes a rule
  only if energy_factor is set.
* Among the layouts that pass, those within 20 % of the least power (or of
  the least water, with optimise = "water") are kept, and the one with the
  fewest nozzles wins: simpler to build and to keep clean.
* No more than max_overspray (10 %) of the water may miss the part: end fans
  finish at the part edges and jets tilted along the pipe aim inside it. Alternatives for each nozzle type are listed.
* With a cavity, bars are added tilted along travel and along the bar; the
  smallest tilt that reaches every wall and the bottom is used.
"""

from __future__ import annotations

import math
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path

from ..catalogs import altamira_tx, choose, comet
from ..hydraulics import pumps
from ..hydraulics.pipes import Pipe
from ..units import gpm_to_lpm
from . import cavity as cav_mod
from . import coverage, impact, nozzles, station
from . import lines as nozzle_lines
from .manifold import PIPE_ID_MM

PUMP_LAYOUTS = ("one", "per_pipe")

# Sizes commonly stocked for pressure-washer flat fans (US gal/min at 4000 psi).
STOCK_SIZES = [1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0, 6.5, 7.0, 8.0, 9.0, 10.0, 12.0, 15.0]
FAN_ANGLES = [15, 25, 40, 65]
# Usual colours of quick-connect pressure-washer tips.
TIP_COLOURS = {0: "red", 15: "yellow", 25: "green", 40: "white", 65: "black"}
NOZZLE_TYPES = ("all", "flat", "rotary", "5", "15", "25", "40", "50", "65", "80", "110")
BAR_MODES = ("auto", "fixed", "oscillating")
PRESSURES_BAR = [2, 3, 4, 5, 7, 10, 12, 15, 18, 20, 25, 30, 40, 50, 70, 85, 100, 120, 150]
CAVITY_TILTS = [20, 25, 30, 35, 40, 45, 50]


@dataclass
class Brief:
    height_m: float  # height of the part to rinse
    conveyor_speed_m_min: float
    distance_min_m: float  # bar to the nearest surface of the part
    manual: station.ManualReference
    distance_max_m: float | None = None  # farthest surface; with a pocket: nearest + pocket depth
    sides: int = 1  # 1 = one face, 2 = both faces (bars on each side)
    name: str = "rinse design"
    pitch_m: float | None = None
    cavity: cav_mod.Cavity | None = None
    dose_factor: float = 1.0
    min_impact_bar: float = 0.0  # force needed at the farthest surface, if the soil needs it
    impact_factor: float = 1.0  # impact ≥ this × the hand lance peak (use the lance's real tip); 0 = not a rule
    impact_safety_pct: float = 0.0  # extra force over the lance, in %: 10 = nozzles hit 10 % harder
    impact_max_pct: float = 0.0  # upper limit over the lance, in %: 30 = at most 30 % harder; 0 = no limit
    max_fan_distance_m: float = 0.5  # orifice to the fan edge on the farthest surface; 0 = no limit
    min_nozzle_pressure_bar: float = 10.0  # jet speed matters for stuck soil: slow sprays do not lift it
    overlap: float = 0.3
    max_pump_bar: float = 150.0  # 25 bar keeps it within multistage centrifugal pumps; ~150 = pressure-washer class
    nozzle_pressure_bar: float | None = None  # fix it, or let the designer choose
    fan_angles: list[int] = field(default_factory=lambda: list(FAN_ANGLES))
    min_size: float = 1.5  # smaller orifices clog with recirculated rinse water
    rotary: bool = False  # include rotary (turbo) nozzles in the recommendation (only if you can buy them)
    nozzle_types: str = "all"  # "all", "flat" (any conventional tip), "rotary", or one angle: "15", "25", "40", "65"
    size: float | None = None  # force one tip size (US gal/min at 4000 psi); None = choose
    bar_mode: str = "fixed"  # "fixed" (rigid pipes), "oscillating" or "auto" (try both)
    max_bars: int = 4  # jet directions (groups of nozzles), both sides together
    pipes_per_side: int = 0  # rigid pipes per side that carry those nozzles; 0 = one pipe per group
    max_size: float | None = None  # largest size considered (pressure-washer units); None = whole line
    nozzle_line: str = "all"  # "all", "qc" (quick-connect tips), "vj" (VeeJet), "meg" (WashJet MEG)
    optimise: str = "power"  # "power": least energy (medium pressure, more recirculated water); "water": least flow
    oscillation_stroke_m: float = 0.25  # also try oscillating bars with this stroke; 0 = fixed only
    energy_factor: float = 0.0  # jet energy ≥ manual × this; 0 = not a rule (soak + chemistry do the work)
    max_strokes_per_min: float = 30.0  # oscillating drive limit
    oscillation_penalty: float = 1.3  # moving parts: an oscillating option must save > 1/1.3 of the power
    supply_length_m: float = 5.0
    supply_fittings_k: float = 5.0
    supply_material: str = "stainless"
    static_bar: float = 0.0
    margin: float = 0.10
    pump_efficiency: float = 0.7  # typical best efficiency of a well-chosen multistage pump
    pump_type: str = "auto"  # auto, multistage or piston: which catalog pump to buy
    max_overspray: float = 0.10  # share of the spray allowed to miss the part
    air_attenuation_m: float = 3.0  # force lost in air: exp(−distance/λ); calibrate with two field tests
    # second field test with another tip at short range: {"spray_angle_deg", "flow_lpm", "pressure_bar",
    # "cleans_at_m"}; with it the air loss is calibrated instead of assumed
    calibration_test: dict | None = None
    calibrated_from_test: bool = False
    schedule: str = "40"
    max_part_temperature_c: float | None = None
    part_length_m: float | None = None  # along travel; default = hand-rinsed area / height
    rinse_time_margin_pct: float = 25.0  # each part under the spray ≥ hand rinse time × (1 + this)
    conveyor_speed_auto: bool = False  # True: rinsekit set the speed from the hand rinse time
    distance_auto: bool = False  # True: rinsekit searches the pipe distance (smallest pump)
    search: dict | None = None  # settings for that search (see optimize.from_dict)
    pumps: str = "one"  # "one" pump for all pipes, or "per_pipe": one smaller pump for each pipe
    match_pump: bool = True  # re-size the tips so the chosen multistage pump runs right without a drive

    def __post_init__(self) -> None:
        if self.height_m <= 0:
            raise ValueError("Height must be positive")
        if not 0 <= self.rinse_time_margin_pct <= 500:
            raise ValueError("rinse_time_margin_pct must be between 0 and 500 %")
        if self.part_length_m is not None and self.part_length_m <= 0:
            raise ValueError("Part length must be positive")
        if self.conveyor_speed_m_min is None or self.conveyor_speed_m_min <= 0:
            self.conveyor_speed_m_min = self.suggested_speed_m_min
            self.conveyor_speed_auto = True
        if self.distance_min_m <= 0:
            raise ValueError("The nearest distance must be positive")
        far = self.distance_min_m + (self.cavity.depth_m if self.cavity else 0.0)
        self.distance_max_m = max(far, self.distance_max_m or 0.0)
        if self.dose_factor <= 0:
            raise ValueError("dose_factor must be positive")
        if self.pumps not in PUMP_LAYOUTS:
            raise ValueError(f"pumps must be one of {PUMP_LAYOUTS}")
        if self.pump_type not in choose.PUMP_TYPES:
            raise ValueError(f"pump_type must be one of {choose.PUMP_TYPES}")
        if not 0 <= self.impact_safety_pct <= 300:
            raise ValueError("impact_safety_pct must be between 0 and 300 %")
        if self.impact_max_pct and not self.impact_safety_pct < self.impact_max_pct <= 1000:
            raise ValueError("impact_max_pct must be above impact_safety_pct (or 0 = no limit)")
        if not 0 <= self.max_overspray < 1:
            raise ValueError("max_overspray must be in [0, 1)")
        if self.sides not in (1, 2):
            raise ValueError("sides must be 1 or 2")
        if self.optimise not in ("water", "power"):
            raise ValueError("optimise must be 'water' or 'power'")
        if self.nozzle_line != "all" and self.nozzle_line not in nozzle_lines.LINES:
            raise ValueError(f"nozzle_line must be 'all' or one of {sorted(nozzle_lines.LINES)}")
        if self.nozzle_types not in NOZZLE_TYPES:
            raise ValueError(f"nozzle_types must be one of {NOZZLE_TYPES}")
        if self.max_bars < self.sides:
            raise ValueError("Need at least one bar per side")
        if self.bar_mode not in BAR_MODES:
            raise ValueError(f"bar_mode must be one of {BAR_MODES}")
        if self.size is not None and self.size <= 0:
            raise ValueError("Tip size must be positive")

    @property
    def restricted(self) -> bool:
        """True if the user narrowed the choice (nozzle type, size or bar mode)."""
        return self.nozzle_types != "all" or self.size is not None or self.nozzle_line != "all"

    @property
    def target_dose(self) -> float:
        return self.manual.dose_l_per_m2 * self.dose_factor

    @property
    def part_length(self) -> float:
        """Length of the part along travel: given, or the hand-rinsed area over the height."""
        return self.part_length_m or self.manual.area_m2 / self.height_m

    @property
    def suggested_speed_m_min(self) -> float:
        """Fastest conveyor that keeps each part under the spray as long as the
        hand rinse that works, plus the margin."""
        t = self.manual.seconds_per_part * (1 + self.rinse_time_margin_pct / 100)
        return round(self.part_length * 60 / t, 2)

    @property
    def line_rinse_time_s(self) -> float:
        """Seconds each part spends passing the spray line (its length / speed)."""
        return self.part_length * 60 / self.conveyor_speed_m_min

    @property
    def target_impact_max(self) -> float | None:
        """Highest impact allowed at the farthest surface, or None."""
        if not self.impact_max_pct or not self.impact_factor or self.manual.peak_impact_bar <= 0:
            return None
        return self.manual.peak_impact_bar * self.impact_factor * (1 + self.impact_max_pct / 100)

    @property
    def target_impact(self) -> float:
        return max(self.min_impact_bar,
                   self.manual.peak_impact_bar * self.impact_factor * (1 + self.impact_safety_pct / 100))


@dataclass
class Option:
    family: str  # "25" = 25° flat fan, "turbo:20" = rotary nozzle with a 20° cone
    size: float
    pressure_bar: float
    cavity_tilt_deg: float | None
    result: station.StationResult
    impact_far_bar: float
    impact_cavity_bar: float | None
    dose: float
    passes: bool
    reasons: list[str]
    oscillating: bool = False
    strokes_per_min: float = 0.0  # needed so every point is swept before the part moves on

    @property
    def code(self) -> str:
        return nozzle_lines.code(self.family, self.size)

    @property
    def full_name(self) -> str:
        """Name to search or order the nozzle by."""
        return nozzle_lines.full_name(self.family, self.size)

    @property
    def spec(self) -> str:
        """Nozzle as written in a station file."""
        return nozzle_lines.spec(self.family, self.size)

    @property
    def label(self) -> str:
        return _family_name(self.family) + (", oscillating bars" if self.oscillating else "")

    @property
    def score(self) -> tuple[float, float, int]:
        f = self.penalty if self.oscillating else 1.0
        flow, kw = self.result.point.flow_lpm * f, self.result.hydraulic_kw * f
        first = flow if self.objective == "water" else kw
        second = kw if self.objective == "water" else flow
        return (round(first, 6), round(second, 6), self.nozzle_count)

    penalty: float = 1.3
    objective: str = "water"

    @property
    def nozzle_count(self) -> int:
        return sum(b.layout.nozzle_count for b in self.result.bars)


@dataclass
class Design:
    brief: Brief
    best: Option | None
    options: list[Option]  # best option for each fan angle
    supply: Pipe | None
    notes: list[str]
    recommended: Option | None = None  # rinsekit's own pick when the brief narrowed the choice


def _faces(brief: Brief) -> list[str]:
    return ["side A", "side B"] if brief.sides == 2 else ["front"]


def bars_per_side(brief: Brief) -> int:
    return max(1, brief.max_bars // brief.sides)


def _bar_plan(brief: Brief, tilt: float | None) -> list[tuple[str, float, float]]:
    """(label, tilt along travel, tilt along the bar) for one face, within max_bars."""
    n = bars_per_side(brief)
    if tilt is None:
        if n == 1:
            return [("straight", 0.0, 0.0)]
        return [("first rinse, 30° against travel", -30.0, 0.0), ("final rinse, straight", 0.0, 0.0)]
    t = float(tilt)
    plans = {
        1: [("straight", 0.0, 0.0)],
        2: [(f"{t:g}° against travel", -t, 0.0), (f"{t:g}° with travel", t, 0.0)],
        3: [(f"{t:g}° against travel", -t, 0.0), ("straight", 0.0, 0.0), (f"{t:g}° with travel", t, 0.0)],
        4: [(f"{t:g}° against travel", -t, 0.0), (f"{t:g}° with travel", t, 0.0),
            (f"{t:g}° toward bar end A", 0.0, -t), (f"{t:g}° toward bar end B", 0.0, t)],
    }
    full = [("straight", 0.0, 0.0)] + plans[4]
    return plans.get(n, full)


def _osc_count(brief: Brief) -> int:
    """Nozzles per oscillating bar: spacing no more than the stroke."""
    return max(1, math.ceil(brief.height_m / brief.oscillation_stroke_m))


def _station(brief: Brief, nz: nozzles.Nozzle, p: float, tilt: float | None,
             distance: float, supply: Pipe | None, with_cavity: bool,
             oscillating: bool = False) -> station.Station:
    bars = []
    for face in _faces(brief):
        for label, t, ct in _bar_plan(brief, tilt):
            bars.append(station.Bar(
                label=f"{face}: {label}" if brief.sides == 2 else label,
                face=face, nozzle=nz, distance_m=distance, tilt_deg=t,
                cross_tilt_deg=ct, overlap=brief.overlap, schedule=brief.schedule,
                oscillating=oscillating, count=_osc_count(brief) if oscillating else None,
            ))
    return station.Station(
        name=brief.name,
        coverage_m=brief.height_m,
        conveyor_speed_m_min=brief.conveyor_speed_m_min,
        bars=bars,
        pump=pumps.DutyRequest(p, brief.margin),
        pump_efficiency=brief.pump_efficiency,
        pipe=supply,
        static_bar=brief.static_bar,
        pitch_m=brief.pitch_m,
        manual=brief.manual,
        cavity=brief.cavity if with_cavity else None,
        max_part_temperature_c=brief.max_part_temperature_c,
    )


def _cavity_tilt(brief: Brief, fan: int) -> tuple[float | None, list[str]]:
    """Smallest tilt that reaches every cavity surface, at both distances."""
    if brief.cavity is None:
        return None, []
    nz = nozzle_lines.nozzle(nozzle_lines.family("vj", fan), 3.0) if fan else nozzles.rotary("030", 20.0)
    limit = brief.cavity.max_tilt_full_wall_deg + 5.0
    for t in CAVITY_TILTS:
        if t > limit:
            break
        ok = True
        faces_at = {brief.distance_min_m}
        if brief.distance_max_m > brief.distance_min_m + brief.cavity.depth_m + 1e-9:
            faces_at.add(brief.distance_max_m - brief.cavity.depth_m)  # part faces at different depths
        for d in sorted(faces_at):
            st = _station(brief, nz, 10.0, t, d, None, True)
            if any(s.coverage < 0.95 for s in station._cavity(st, 10.0)):
                ok = False
                break
        if ok:
            return float(t), []
    t = float(min(CAVITY_TILTS, key=lambda x: abs(x - brief.cavity.max_tilt_full_wall_deg)))
    st = _station(brief, nz, 10.0, t, brief.distance_min_m, None, True)
    missed = [f"{c.surface} {c.coverage:.0%}" for c in station._cavity(st, 10.0) if c.coverage < 0.95]
    return t, [f"pocket not fully reached ({', '.join(missed)})"]


def supply_pipe(brief: Brief, flow_lpm: float, max_velocity: float = 3.0) -> Pipe:
    """Smallest pipe on the schedule with velocity ≤ max_velocity."""
    for nominal, d in PIPE_ID_MM[brief.schedule].items():
        if d < 15.0:  # nothing smaller than 1/2" for the supply line
            continue
        pipe = Pipe(brief.supply_length_m, d, brief.supply_material, brief.supply_fittings_k)
        if pipe.velocity(flow_lpm) <= max_velocity:
            pipe.notes.append(nominal)
            return pipe
    d = list(PIPE_ID_MM[brief.schedule].values())[-1]
    return Pipe(brief.supply_length_m, d, brief.supply_material, brief.supply_fittings_k)


def _rows(brief: Brief, layouts: list[tuple[int, float, float]]) -> list[tuple[float, list[float]]]:
    """(travel tilt, nozzle centre heights) for each jet direction laid along the bar."""
    out = []
    for n, sp, tilt in layouts:
        first = (brief.height_m - (n - 1) * sp) / 2
        out.append((tilt, [first + k * sp for k in range(n)]))
    return out


def _layouts(r) -> list[tuple[int, float, float]]:
    """Layouts of the jet directions that are not tilted along the pipe."""
    ls = [(b.layout.nozzle_count, b.layout.spacing_m, b.bar.tilt_deg) for b in r.bars if not b.bar.cross_tilt_deg]
    return ls or [(b.layout.nozzle_count, b.layout.spacing_m, b.bar.tilt_deg) for b in r.bars]


def weakest_impacts(brief: Brief, nz: nozzles.Nozzle, p: float,
                    layouts: list[tuple[int, float, float]]) -> tuple[float, float | None]:
    """Impact at the weakest point of the face at its farthest distance, and of
    the cavity bottom: every fan's own profile (cos⁴ toward its edge), fans of
    one direction adding where they overlap, the part's top and bottom edges
    reached by one fan only."""
    rows = _rows(brief, layouts)
    def at(surface_of):
        best_rows = {}
        for tilt, cs in rows:
            best_rows.setdefault(round(surface_of(tilt), 4), []).append(cs)
        return min(impact.weakest_impact_bar(nz, p, surf, rs, brief.height_m) for surf, rs in best_rows.items())
    far = at(lambda t: brief.distance_max_m / math.cos(math.radians(t)))
    cav = None
    if brief.cavity is not None:
        cav = at(lambda t: brief.distance_min_m / math.cos(math.radians(t)) + brief.cavity.depth_m)
    return far, cav


def fan_reach_m(brief: Brief, nz: nozzles.Nozzle, tilt: float | None) -> float:
    """Path from a fan nozzle to the edge of its fan on the farthest surface it
    must clean (the cavity bottom, reached with the cavity tilt)."""
    far = brief.distance_max_m
    if brief.cavity is not None:
        far = max(far, brief.distance_min_m / math.cos(math.radians(tilt or 0.0)) + brief.cavity.depth_m)
    return impact.edge_path_m(nz, far)


def overspray(bars: list, height_m: float) -> float:
    """Share of the sprayed water that lands outside the part (flow-weighted).

    Along each bar the fans cover (n − 1)·spacing + footprint; anything beyond
    the part height is wasted. Measured at the nearest surface, where the part
    edges are."""
    total = wasted = 0.0
    for br in bars:
        n = br.layout.nozzle_count
        span = (n - 1) * br.layout.spacing_m + br.layout.footprint_width_m
        q = br.flow_lpm
        total += q
        if span > height_m:
            wasted += q * (1 - height_m / span)
    return wasted / total if total else 0.0


def _option(brief: Brief, fam: str, size: float, p: float, tilt: float | None,
            osc: bool = False, cavity_miss: list[str] | None = None) -> Option:
    nz = _nozzle(fam, size)
    st = _station(brief, nz, p, tilt, brief.distance_min_m, None, False, osc)
    q = sum(b.flow_lpm for b in station.evaluate(st).bars)
    st.pipe = supply_pipe(brief, q * (1 + brief.margin))
    r = station.evaluate(st)
    far, cav_imp = weakest_impacts(brief, nz, p, _layouts(r))
    dose = min(f.dose_l_per_m2 for f in r.faces)
    reasons = list(cavity_miss or [])
    reach = fan_reach_m(brief, nz, tilt)
    if brief.max_fan_distance_m and reach > brief.max_fan_distance_m + 1e-9:
        reasons.append(f"fan edge {reach * 100:.0f} cm from the nozzle > useful reach "
                       f"{brief.max_fan_distance_m * 100:.0f} cm (the sheet breaks up)")
    waste = overspray(r.bars, brief.height_m)
    if waste > brief.max_overspray + 1e-9:
        reasons.append(f"{waste:.0%} of the water misses the part (max {brief.max_overspray:.0%})")
    if dose < brief.target_dose * 0.999:
        reasons.append(f"dose {dose:.1f} < {brief.target_dose:.1f} L/m²")
    if far < brief.target_impact:
        reasons.append(f"impact at farthest point {far:.4f} < {brief.target_impact:.4f} bar")
    if brief.target_impact_max is not None and far > brief.target_impact_max:
        reasons.append(f"impact at farthest point {far:.4f} > {brief.target_impact_max:.4f} bar (too hard)")
    if cav_imp is not None and cav_imp < brief.target_impact:
        reasons.append(f"impact at cavity bottom {cav_imp:.4f} < {brief.target_impact:.4f} bar")
    energy = min(f.energy_kj_per_m2 for f in r.faces)
    if brief.energy_factor and energy < brief.manual.energy_kj_per_m2 * brief.energy_factor:
        reasons.append(f"jet energy {energy:.1f} < {brief.manual.energy_kj_per_m2 * brief.energy_factor:.1f} kJ/m²")
    if r.point.pump_pressure_bar * (1 + brief.margin) > brief.max_pump_bar:
        reasons.append(f"pump pressure above {brief.max_pump_bar:g} bar")
    strokes = 0.0
    if osc:
        # One stroke while the part travels one footprint width (fan turned along travel).
        width = coverage.spray_width(brief.distance_min_m, nz.spray_angle_deg)
        strokes = brief.conveyor_speed_m_min / width
        if strokes > brief.max_strokes_per_min:
            reasons.append(f"needs {strokes:.0f} strokes/min > {brief.max_strokes_per_min:g}")
    for br in r.bars:
        if br.pipe and br.pipe.flow_variation > 0.05:
            reasons.append("uneven flow along a bar")
            break
    opt = Option(fam, size, p, tilt, r, far, cav_imp, dose, not reasons, reasons, osc, strokes)
    opt.penalty = brief.oscillation_penalty
    opt.objective = brief.optimise
    return opt


def _nozzle(family: str, size: float) -> nozzles.Nozzle:
    return nozzle_lines.nozzle(family, size)


def _sizes(brief: Brief, fam: str) -> list[float]:
    if brief.size:
        return [brief.size]
    return [s for s in nozzle_lines.sizes(fam)
            if s >= brief.min_size and (brief.max_size is None or s <= brief.max_size)]


def _families(brief: Brief) -> list[str]:
    lines_ = list(nozzle_lines.LINES) if brief.nozzle_line == "all" else [brief.nozzle_line]
    out = []
    if brief.nozzle_types != "rotary":
        for key in lines_:
            for ang in nozzle_lines.LINES[key].angles:
                if brief.nozzle_types.isdigit() and ang != int(brief.nozzle_types):
                    continue
                if key == "qc" and not brief.nozzle_types.isdigit() and ang not in brief.fan_angles:
                    continue
                out.append(nozzle_lines.family(key, ang))
    if brief.nozzle_types == "rotary" or (brief.nozzle_types == "all" and brief.rotary):
        out.append("turbo:20")
    return out


def calibrate(brief: Brief) -> str | None:
    """Set air_attenuation_m from the second field test, if there is one.
    Returns a note for the report."""
    t = brief.calibration_test
    if not t:
        return None
    test_nozzle = nozzles.from_measurement(float(t["flow_lpm"]), float(t["pressure_bar"]),
                                           float(t.get("spray_angle_deg", 65)))
    lam = impact.calibrate_attenuation(
        (brief.manual.nozzle, brief.manual.pressure_bar, brief.manual.distance_m),
        (test_nozzle, float(t["pressure_bar"]), float(t["cleans_at_m"])))
    if lam is None:
        return ("The two field tests do not agree for any air loss between 0.2 and 50 m; "
                f"kept λ = {brief.air_attenuation_m:g} m. Check the flows, pressures and distances.")
    brief.air_attenuation_m = round(lam, 2)
    brief.calibrated_from_test = True
    return (f"Air loss calibrated from the two field tests: λ = {brief.air_attenuation_m:g} m "
            f"({t.get('spray_angle_deg', 65):g}° tip, {t['flow_lpm']:g} L/min at {t['pressure_bar']:g} bar, "
            f"cleans up to {t['cleans_at_m']:g} m).")


def pump_duty(d: Design) -> tuple[int, float, float]:
    """(number of pumps, flow of each, pressure) asked of the supplier, margin included.
    With one pump per pipe, each pipe gets its own pump at the same pressure."""
    o, m = d.best, d.brief.margin
    q, p = o.result.point.flow_lpm * (1 + m), o.result.point.pump_pressure_bar * (1 + m)
    n = max(1, len(physical_pipes(d))) if d.brief.pumps == "per_pipe" else 1
    return n, q / n, p


@dataclass
class PumpMatch:
    """Nozzles re-sized for the catalog pump that was chosen: where that pump
    really runs with fixed nozzles and no speed control."""
    design: Design
    model: str
    pumps: int
    flow_each_lpm: float        # at the pump, where its curve meets the nozzles
    pump_bar: float
    nozzle_bar: float
    force_pct: float            # weakest point over the lance
    bep_ratio: float            # running flow / best-efficiency flow
    shaft_kw_each: float
    note: str


def match_to_pump(d: Design) -> PumpMatch | None:
    """Pick the smallest Altamira multistage pump, and the tip size for it, such
    that the pump without a speed drive runs where its curve meets the nozzles
    with: the nozzles inside their datasheet pressure range and above the
    minimum, the force at the weakest point inside the target window, the dose
    met, the motor not overloaded. Among equal motors, the one running nearest
    its best-efficiency flow. Same line, angle, nozzle count and layout."""
    from ..catalogs import altamira_tx as tx
    o, b = d.best, d.brief
    if o is None or nozzle_lines.split(o.family)[0] == "turbo":
        return None
    n_pumps, q1, p1 = pump_duty(d)
    c = choose.choose(q1, p1, b.pump_type)
    if c.pump_type != "multistage":
        return None
    r = o.result
    ratio = r.point.pump_pressure_bar / o.pressure_bar          # pump / nozzle pressure (losses ∝ Q²)
    per_pump = o.nozzle_count / n_pumps
    lo_line, hi_line = nozzle_lines.pressure_range(o.family)
    p_lo, p_hi = max(lo_line, b.min_nozzle_pressure_bar), hi_line
    weak0 = min(o.impact_far_bar, o.impact_cavity_bar if o.impact_cavity_bar is not None else math.inf)
    tmin, tmax = b.target_impact, b.target_impact_max
    sizes = _sizes(b, o.family)
    best = None  # (motor HP, distance from best efficiency, size, nozzle bar, flow, model)
    for model in tx.models():
        if best is not None and model.hp > best[0]:
            continue
        for size in sizes:
            nz = _nozzle(o.family, size)
            lo, hi = 0.05, model.head_shutoff_m / tx.BAR_TO_M
            for _ in range(50):  # nozzle pressure where the pump curve meets the nozzles
                pn = (lo + hi) / 2
                if model.head_m(per_pump * nz.flow(pn)) > ratio * pn * tx.BAR_TO_M:
                    lo = pn
                else:
                    hi = pn
            q = per_pump * nz.flow(pn)
            if not (model.q_min_lpm <= q <= model.q_max_lpm) or not (p_lo <= pn <= p_hi):
                continue
            weak = weak0 * (size / o.size) * (pn / o.pressure_bar)  # impact ∝ flow × speed
            if weak < tmin * 0.999 or (tmax is not None and weak > tmax * 1.001):
                continue
            if o.dose * (size / o.size) * math.sqrt(pn / o.pressure_bar) < b.target_dose * 0.999:
                continue
            shaft = 1000 * 9.81 * (q / 60000) * model.head_m(q) / model.efficiency / 1000
            if shaft > model.hp * 0.7457:  # motor must carry it without overload
                continue
            key = (model.hp, abs(q / model.q_nominal_lpm - 1))
            if best is None or key < best[:2]:
                best = (model.hp, key[1], size, pn, q, model)
    if best is None:
        return None
    _, _, size, pn, q, model = best
    line, angle = nozzle_lines.split(o.family)
    b2 = replace(b, nozzle_line=line, nozzle_types=str(angle), size=size, nozzle_pressure_bar=round(pn, 2),
                 distance_auto=False)
    d2 = design(b2)
    if d2.best is None or not d2.best.passes:
        return None
    o2 = d2.best
    weak = min(o2.impact_far_bar, o2.impact_cavity_bar if o2.impact_cavity_bar is not None else math.inf)
    force = (weak / b.manual.peak_impact_bar - 1) * 100 if b.manual.peak_impact_bar > 0 else 0.0
    h = model.head_m(q)
    shaft = 1000 * 9.81 * (q / 60000) * h / model.efficiency / 1000
    note = (f"Nozzles matched to the pump: {n_pumps if n_pumps > 1 else 'one'} × Altamira {model.code} "
            f"({model.hp:g} HP) without a speed drive runs at {q:.0f} L/min and {h / tx.BAR_TO_M:.1f} bar; "
            f"the {o2.code} tips then work at {pn:.1f} bar (datasheet range {lo_line:.1f}–{hi_line:.0f} bar), "
            f"force at the weakest point {force:+.0f} % over the lance, pump at "
            f"{q / model.q_nominal_lpm:.0%} of its best-efficiency flow.")
    d2.notes.insert(0, note)
    d2.brief.distance_auto = b.distance_auto
    return PumpMatch(d2, model.code, n_pumps, q, h / tx.BAR_TO_M, pn, force, q / model.q_nominal_lpm, shaft, note)


def design(brief: Brief) -> Design:
    if brief.distance_auto:
        from . import optimize
        s = optimize.search(replace(brief, distance_auto=False), **optimize.from_dict({"search": brief.search or {}}))
        if s.best is None:
            d = design(replace(brief, distance_auto=False))
            d.notes.insert(0, "No pipe distance in the search range meets every rule; "
                              f"shown at {brief.distance_min_m * 100:.0f} cm.")
            return d
        d = s.best.design
        t = s.best.point
        lo, hi = s.zones[0].lo_m, s.zones[-1].hi_m
        d.notes.insert(0, f"Pipe distance chosen by rinsekit: {t.distance_m * 100:.0f} cm from the face, "
                          f"{t.pipes} pipe(s) per side, {t.bars} jet directions (searched {lo * 100:.0f}–"
                          f"{hi * 100:.0f} cm, {s.evaluations} layouts). Type a distance to try your own.")
        d.brief.distance_auto = True
        return d
    note = calibrate(brief) if brief.calibration_test and not brief.calibrated_from_test else None
    with impact.attenuation(brief.air_attenuation_m):
        d = _design(brief)
    if note:
        d.notes.insert(0, note)
    return d


def _design(brief: Brief) -> Design:
    notes: list[str] = []
    pressures = [brief.nozzle_pressure_bar] if brief.nozzle_pressure_bar else [
        p for p in PRESSURES_BAR if brief.min_nozzle_pressure_bar <= p <= brief.max_pump_bar
    ] or [brief.max_pump_bar]
    families = _families(brief)
    tilt_cache: dict[int, tuple[float | None, list[str]]] = {}
    probe_cache: dict[tuple[int, bool], tuple[int, int]] = {}
    area_rate = brief.conveyor_speed_m_min * brief.height_m  # m²/min per face
    options: list[Option] = []
    for fam in families:
        line, spread = nozzle_lines.split(fam)
        sizes = _sizes(brief, fam)
        if not sizes:
            continue
        ckey = 0 if line == "turbo" else spread
        if ckey not in tilt_cache:
            tilt_cache[ckey] = _cavity_tilt(brief, ckey)
        tilt, cav_miss = tilt_cache[ckey]
        modes = {"fixed": [False], "oscillating": [True]}.get(
            brief.bar_mode, [False] + ([True] if brief.oscillation_stroke_m > 0 else []))
        for osc in modes:
            if (ckey, osc) not in probe_cache:
                probe = station.evaluate(_station(brief, _nozzle(fam, sizes[0]), 10.0, tilt,
                                                  brief.distance_min_m, None, False, osc))
                probe_cache[(ckey, osc)] = (
                    max(sum(b.layout.nozzle_count for b in probe.bars if b.bar.face == f) for f in _faces(brief)),
                    sum(b.layout.nozzle_count for b in probe.bars),
                    overspray(probe.bars, brief.height_m),
                    _layouts(probe))
            per_face, total, waste, lays = probe_cache[(ckey, osc)]
            cav_path = None
            if brief.cavity is not None:
                cav_path = brief.distance_min_m / math.cos(math.radians(tilt or 0.0)) + brief.cavity.depth_m
            p_min, p_max = nozzle_lines.pressure_range(fam)
            fam_pressures = [x for x in pressures if p_min <= x <= p_max]
            if not fam_pressures:
                continue
            screened = []
            for p in fam_pressures:
                for size in sizes:
                    nz = _nozzle(fam, size)
                    q = nz.flow(p)
                    dose = per_face * q / area_rate
                    far, cav = weakest_impacts(brief, nz, p, lays)
                    reach = fan_reach_m(brief, nz, tilt)
                    ok = (waste <= brief.max_overspray + 1e-9
                          and (not brief.max_fan_distance_m or reach <= brief.max_fan_distance_m + 1e-9)
                          and dose >= brief.target_dose * 0.999 and far >= brief.target_impact
                          and (brief.target_impact_max is None or far <= brief.target_impact_max)
                          and (cav is None or cav >= brief.target_impact))
                    cost = (q * total, q * total * p) if brief.optimise == "water" else (q * total * p, q * total)
                    screened.append((not ok, cost, total, p, size))
            screened.sort()
            chosen: Option | None = None
            for bad, _, _, p, size in screened[:12]:
                if bad:
                    break
                opt = _option(brief, fam, size, p, tilt, osc, cav_miss)
                if opt.passes:
                    chosen = opt
                    break
            if chosen is None:
                # Nothing passes: show how close this family gets (hardest hit that still meets the dose).
                top = max(fam_pressures)
                nz_q = {size: _nozzle(fam, size).flow(top) for size in sizes}
                size = next((sz for sz in sizes if per_face * nz_q[sz] / area_rate >= brief.target_dose * 0.999),
                            sizes[-1])
                chosen = _option(brief, fam, size, top, tilt, osc, cav_miss)
            options.append(chosen)
    passing = [o for o in options if o.passes]
    best = _pick(passing)
    if best is None and brief.target_impact_max is not None:
        # The tip sizes jump in steps: no size lands inside the window. Drop the
        # upper limit and say so, rather than return nothing.
        d = _design(replace(brief, impact_max_pct=0.0))
        if d.best is not None:
            got = (d.best.impact_far_bar / brief.manual.peak_impact_bar - 1) * 100
            d.notes.insert(0, f"No tip size lands between +{brief.impact_safety_pct:g} % and "
                              f"+{brief.impact_max_pct:g} % of the lance force (sizes come in steps); "
                              f"the closest layout above the minimum is shown (+{got:.0f} %). "
                              "Widen the window or change the bar distance.")
            d.brief = brief
            return d
    if best is None:
        notes.append("No layout meets every rule. Look at the reasons in the options table: "
                     "move the bars closer, allow a higher pump pressure or lower the impact target.")
    rec = None
    if brief.restricted:
        free = replace(brief, nozzle_types="all", size=None, nozzle_line="all")
        rec = _design(free).best
    return Design(brief, best, options, best.result.station.pipe if best else None, notes, rec)


def _pick(passing: list[Option], tolerance: float = 0.20) -> Option | None:
    """Least power (or water), but among the layouts within `tolerance` of the
    best, the one with the fewest nozzles: simpler to build and to keep clean."""
    if not passing:
        return None
    best_first = min(o.score[0] for o in passing)
    near = [o for o in passing if o.score[0] <= best_first * (1 + tolerance) + 1e-12]
    return min(near, key=lambda o: (o.nozzle_count, o.score))


def _family_name(fam: str) -> str:
    return nozzle_lines.name(fam)


# ---- input -------------------------------------------------------------------


def _auto_float(v, default):
    """A number from a file or form; empty, 0 or "auto" gives the default."""
    if v in (None, "", "auto", 0):
        return default
    return float(v)


def _speed(v) -> float:
    """Conveyor speed from a file or form: empty, 0 or "auto" = let rinsekit suggest it."""
    if v in (None, "", "auto", 0):
        return 0.0
    return float(v)


def from_dict(cfg: dict) -> Brief:
    part = cfg["part"]
    bars = cfg.get("bars", {})
    rules = cfg.get("rules", {})
    pump = cfg.get("pump", {})
    supply = cfg.get("supply_pipe", {})
    kw = dict(
        height_m=float(part["height_m"]),
        conveyor_speed_m_min=_speed(part.get("conveyor_speed_m_min")),
        distance_min_m=_auto_float(bars.get("distance_min_m"), 0.15),
        distance_auto=_auto_float(bars.get("distance_min_m"), None) is None,
        search=dict(cfg["search"]) if cfg.get("search") else None,
        distance_max_m=float(bars["distance_max_m"]) if bars.get("distance_max_m") not in (None, "") else None,
        manual=station.ManualReference(**cfg["manual_reference"]),
        sides=int(bars.get("sides", 1)),
        name=cfg.get("name", "rinse design"),
        pitch_m=part.get("pitch_m"),
        cavity=cav_mod.Cavity(**cfg["cavity"]) if cfg.get("cavity") else None,
        max_part_temperature_c=part.get("max_temperature_c"),
        part_length_m=_auto_float(part.get("width_m", part.get("length_m")), None),
    )
    if "rotary" in rules:
        kw["rotary"] = bool(rules["rotary"])
    if cfg.get("calibration_test"):
        kw["calibration_test"] = dict(cfg["calibration_test"])
    if rules.get("optimise"):
        kw["optimise"] = str(rules["optimise"])
    if rules.get("nozzle_line"):
        kw["nozzle_line"] = str(rules["nozzle_line"])
    if rules.get("nozzle_types"):
        kw["nozzle_types"] = str(rules["nozzle_types"])
    if rules.get("size") not in (None, "", "auto", 0):
        kw["size"] = float(rules["size"])
    if bars.get("max_bars"):
        kw["max_bars"] = int(bars["max_bars"])
    if bars.get("pipes_per_side") not in (None, "", 0):
        kw["pipes_per_side"] = int(bars["pipes_per_side"])
    if rules.get("bar_mode"):
        kw["bar_mode"] = str(rules["bar_mode"])
    if part.get("rinse_time_margin_pct") not in (None, ""):
        kw["rinse_time_margin_pct"] = float(part["rinse_time_margin_pct"])
    for key in ("dose_factor", "min_impact_bar", "impact_factor", "impact_safety_pct", "impact_max_pct",
                "max_fan_distance_m", "max_overspray", "air_attenuation_m", "min_nozzle_pressure_bar", "overlap", "min_size", "max_size", "energy_factor",
                "oscillation_stroke_m", "max_strokes_per_min"):
        if key in rules:
            kw[key] = float(rules[key])
    if "fan_angles" in rules:
        kw["fan_angles"] = [int(a) for a in rules["fan_angles"]]
    for src, dst in (("max_pressure_bar", "max_pump_bar"), ("nozzle_pressure_bar", "nozzle_pressure_bar"),
                     ("margin", "margin"), ("efficiency", "pump_efficiency"), ("static_bar", "static_bar")):
        if pump.get(src) not in (None, ""):
            kw[dst] = float(pump[src])
    if pump.get("pumps"):
        kw["pumps"] = str(pump["pumps"])
    if "match_pump" in pump:
        kw["match_pump"] = bool(pump["match_pump"])
    if pump.get("pump_type"):
        kw["pump_type"] = str(pump["pump_type"])
    if "length_m" in supply:
        kw["supply_length_m"] = float(supply["length_m"])
    if "fittings_k" in supply:
        kw["supply_fittings_k"] = float(supply["fittings_k"])
    if "material" in supply:
        kw["supply_material"] = supply["material"]
    if "schedule" in bars:
        kw["schedule"] = str(bars["schedule"])
    return Brief(**kw)


def load(path: str | Path) -> Brief:
    with open(path, "rb") as fh:
        return from_dict(tomllib.load(fh))


# ---- output ------------------------------------------------------------------


def _lance_kw(b: Brief) -> float:
    return station.power.hydraulic_power_kw(b.manual.flow_lpm, b.manual.pressure_bar)


def _pipe_name(d_mm: float, schedule: str) -> str:
    for nominal, d in PIPE_ID_MM[schedule].items():
        if abs(d - d_mm) < 0.05:
            return f'{nominal} sch {schedule}'
    return f"{d_mm:g} mm ID"


def _speed_line(b: Brief) -> str:
    hand = b.manual.seconds_per_part
    want = hand * (1 + b.rinse_time_margin_pct / 100)
    head = (f"- Conveyor speed suggested by rinsekit: **{b.conveyor_speed_m_min:g} m/min**" if b.conveyor_speed_auto
            else f"- Conveyor speed: {b.conveyor_speed_m_min:g} m/min (suggested ≤ {b.suggested_speed_m_min:g} m/min)")
    tail = (f": each part ({b.part_length:.2f} m long) spends {b.line_rinse_time_s:.0f} s passing the spray, "
            f"vs {hand:g} s by hand + {b.rinse_time_margin_pct:g} % margin = {want:.0f} s")
    if not b.conveyor_speed_auto and b.line_rinse_time_s < want * 0.999:
        tail += " – **shorter than the hand rinse with margin: slow the conveyor down**"
    return head + tail


def render(d: Design) -> str:
    with impact.attenuation(d.brief.air_attenuation_m):
        return _render(d)


def _render(d: Design) -> str:
    b = d.brief
    lines = [f"# {b.name}", ""]
    lines += [
        "## Brief",
        f"- Height to rinse: {b.height_m:g} m, conveyor {b.conveyor_speed_m_min:g} m/min, "
        f"{'both sides' if b.sides == 2 else 'one side'}",
        _speed_line(b),
        f"- Bars {b.distance_min_m * 100:g} cm from the nearest surface, "
        f"{b.distance_max_m * 100:g} cm from the farthest",
        f"- By hand: {b.manual.flow_lpm:g} L/min at {b.manual.pressure_bar:g} bar, "
        f"{b.manual.spray_angle_deg:g}° tip at {b.manual.distance_m:g} m, "
        f"{b.manual.seconds_per_part:g} s for {b.manual.area_m2:g} m² → "
        f"{b.manual.dose_l_per_m2:.1f} L/m², peak impact {b.manual.peak_impact_bar:.4f} bar"
        + (f" (it no longer cleans at {b.manual.fails_at_m:g} m: "
           f"{b.manual.threshold_impact_bar[0]:.4f} bar, so the soil lets go between "
           f"{b.manual.threshold_impact_bar[0]:.4f} and {b.manual.peak_impact_bar:.4f} bar)" if b.manual.fails_at_m else ""),
        f"- Jet force lost in air: exp(−distance / {b.air_attenuation_m:g} m) "
        + ("(calibrated from the field tests)" if b.calibrated_from_test else
           "(assumed: calibrate with a second test, another tip at short range)"),
        f"- Targets: dose ≥ {b.target_dose:.1f} L/m² per face"
        + (f", impact ≥ {b.target_impact:.4f} bar at the farthest surface"
           + (f" (lance × {b.impact_factor:g} + {b.impact_safety_pct:g} % safety margin)"
              if b.impact_safety_pct and b.impact_factor else "")
           + (f" and ≤ {b.target_impact_max:.4f} bar (at most +{b.impact_max_pct:g} %)"
              if b.target_impact_max is not None else "") if b.target_impact > 0 else
           " (impact shown, not a rule)") + (", every cavity surface reached" if b.cavity else ""),
        "",
    ]
    o = d.best
    if o is None:
        lines += ["## No layout found", ""] + [f"- {n}" for n in d.notes] + [""]
        lines += _options_table(d)
        return "\n".join(lines).rstrip() + "\n"
    r = o.result
    m = b.margin
    _n, _q1, _p1 = pump_duty(d)
    _npumps = f"{_n} × " if _n > 1 else ""
    lines += [
        "## What to buy and how to mount it",
        f"- **Nozzle: {_nozzle_words(o)}, size {o.size:g} → code {o.code}** "
        f"(×{o.nozzle_count}), {r.bars[0].flow_per_nozzle_lpm:.2f} L/min each at {o.pressure_bar:g} bar",
        f"- **Bars: {len(r.bars)} {'oscillating' if o.oscillating else 'fixed'}**, "
        f"{r.bars[0].layout.nozzle_count} nozzles each, mounted {b.distance_min_m * 100:g} cm from the nearest surface",
        f"- **Pump: {_npumps}{_q1:.1f} L/min at {_p1:.1f} bar** "
        f"({_q1 / 3.78541:.1f} gpm, {_p1 * 14.5038:.0f} psi, {_p1 * 10.2:.0f} m)"
        + (" – one pump for each pipe" if _n > 1 else "") + f" – includes {m:.0%} margin; "
        f"{pumps.suggest_pump_type(_p1)}, motor ≈ "
        f"{station.power.select_motor_hp(r.shaft_kw * (1 + m) ** 2 / _n):g} HP" + (" each" if _n > 1 else ""),
        f"- Power: {r.hydraulic_kw * (1 + m) ** 2:.1f} kW of water power ≈ "
        f"{r.hydraulic_kw * (1 + m) ** 2 / _lance_kw(b):.1f} × the hand pressure washer "
        f"({_lance_kw(b):.2f} kW): the line rinses the whole part at once, the lance one stripe at a time",
        f"- Supply pipe pump → bars: {_pipe_name(d.supply.diameter_mm, b.schedule)}, "
        f"{d.supply.velocity(r.point.flow_lpm):.1f} m/s, loss {r.point.pipe_loss_bar:.2f} bar "
        f"over {b.supply_length_m:g} m",
        "",
        "| Bar | Face | Angle along travel | Angle along bar | Nozzles | Spacing | Bar length | Bar pipe |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for br in r.bars:
        bar = br.bar
        lines.append(
            f"| {bar.label} | {bar.face} | {bar.tilt_deg:+g}° | {bar.cross_tilt_deg:+g}° | "
            f"{br.layout.nozzle_count} | {br.layout.spacing_m * 100:.1f} cm | {br.bar_length_m * 100:.0f} cm | "
            f"{_pipe_name(br.pipe.diameter_mm, bar.schedule) if br.pipe else '–'} |"
        )
    imp_target = (f"≥ {b.target_impact:.4f}" + (f", ≤ {b.target_impact_max:.4f}" if b.target_impact_max else "")
                  if b.target_impact > 0 else "not required")
    pipes = physical_pipes(d)
    if b.pipes_per_side and len(pipes) < len(r.bars):
        lines += ["", "**Pipes to build** (the jet directions above, mounted on fewer rigid pipes):", "",
                  "| Pipe | Nozzles from the bottom up (height on the part) | Length | Pipe size | Flow in |",
                  "|---|---|---|---|---|"]
        for p in pipes:
            order = " / ".join((f"{a:+g}° travel" if a else (f"{c:+g}° along pipe" if c else "straight"))
                               + f" at {y * 100:.0f} cm" for (a, c), y in zip(p.nozzles, p.positions_m))
            lines.append(f"| {p.name} | {order} | {p.length_m * 100:.0f} cm | "
                         f"{_pipe_name(p.pipe.diameter_mm, b.schedule) if p.pipe else '–'} | "
                         f"{p.pipe.inlet_flow_lpm:.0f} L/min at {p.pipe.inlet_velocity_m_s:.1f} m/s |")
        gaps = pipe_gaps(d, pipes)
        lines += [""] + [f"- ⚠ {g}" for g in gaps] if gaps else [""]
        lines.append("Each nozzle keeps its own angle: use angled nipples or adjustable ball-joint holders "
                     "(\"along pipe\" tilts the jet toward one end of the pipe).")
    if o.oscillating:
        lines += ["", f"Bars oscillate along their length: stroke ≥ "
                  f"{max(br.layout.spacing_m for br in r.bars) * 100:.0f} cm (one nozzle spacing), "
                  f"≥ {math.ceil(o.strokes_per_min)} strokes/min."
                  + ("" if o.family.startswith("turbo") else " Turn the fans so they lie along travel.")]
    lines += [
        "",
        ("" if o.oscillating or o.family.startswith("turbo") else
         "Turn flat fans about 10° about the bar axis so neighbouring fans do not collide; "
         "the fan lies along the bar, which is what reaches the pocket's end walls. ")
        + "\"Against travel\" points the jet toward the incoming part.",
        "",
        "## Checks",
        "| Check | Automatic | By hand | Target |",
        "|---|---|---|---|",
        f"| Water dose per face | {o.dose:.1f} L/m² | {b.manual.dose_l_per_m2:.1f} L/m² | ≥ {b.target_dose:.1f} |",
        f"| Peak impact, nearest surface | {r.bars[0].peak_impact_bar:.3f} bar | {b.manual.peak_impact_bar:.4f} bar | – |",
        f"| Impact at the fan edge, farthest surface | {o.impact_far_bar:.4f} bar | {b.manual.peak_impact_bar:.4f} bar | {imp_target} |",
    ]
    if o.impact_cavity_bar is not None:
        lines.append(f"| Impact at the fan edge, cavity bottom | {o.impact_cavity_bar:.4f} bar | – | {imp_target} |")
        lines.append(f"| Cavity bars tilt | {o.cavity_tilt_deg:g}° | – | reach every wall |")
    energy = min(f.energy_kj_per_m2 for f in r.faces)
    lines.append(f"| Jet energy per face | {energy:.1f} kJ/m² | {b.manual.energy_kj_per_m2:.1f} kJ/m² | "
                 + (f"≥ {b.manual.energy_kj_per_m2 * b.energy_factor:.1f} |" if b.energy_factor else "not required |"))
    worst_var = max((br.pipe.flow_variation for br in r.bars if br.pipe), default=0.0)
    lines.append(f"| Flow difference along a bar | {worst_var:.1%} | – | ≤ 5 % |")
    lines.append("")
    _n, _q1, _p1 = pump_duty(d)
    if _n > 1:
        lines += [f"Catalog pumps below are for ONE of the {_n} pumps (one per pipe): {_q1:.0f} L/min at {_p1:.1f} bar.", ""]
    lines += choose.render(_q1, _p1, b.pump_type)
    lines += altamira_tx.render_candidates(_q1, _p1, o.pressure_bar)
    lines += comet.render_candidates(_q1, _p1)
    lines += _recommendation_section(d)
    lines += _size_table(d)
    lines += _conventional_section(d) if not d.brief.restricted else []
    lines += _options_table(d)
    if d.notes:
        lines += ["## Notes", ""] + [f"- {n}" for n in d.notes] + [""]
    lines += ["## Station file", "",
              "The chosen layout as a station file. Paste it into a .toml and run "
              "`rinsekit spray station` (or load it in the Spray rinse tab) to fine-tune bar by bar.", "",
              "```toml", station_toml(d).rstrip(), "```", ""]
    lines += ["---", "", "Full station check of the chosen layout:", ""]
    full = station.report(station.evaluate(_station(b, o.result.bars[0].bar.nozzle, o.pressure_bar,
                                                    o.cavity_tilt_deg, b.distance_min_m, d.supply, True,
                                                    o.oscillating)), catalog=False)
    lines += ["#" + ln if ln.startswith("#") else ln for ln in full.splitlines()[1:]]
    return "\n".join(lines).rstrip() + "\n"


def _nozzle_words(o: Option) -> str:
    return nozzle_lines.words(o.family)


def _option_line(o: Option, margin: float) -> str:
    r = o.result
    return (f"{_nozzle_words(o)}, code {o.code} × {o.nozzle_count} on {len(r.bars)} "
            f"{'oscillating' if o.oscillating else 'fixed'} bars → pump {r.point.flow_lpm * (1 + margin):.0f} L/min "
            f"at {r.point.pump_pressure_bar * (1 + margin):.1f} bar")


def _recommendation_section(d: Design) -> list[str]:
    rec, b = d.recommended, d.brief
    if rec is None:
        return []
    o = d.best
    if o is not None and rec.code == o.code and rec.oscillating == o.oscillating \
            and rec.pressure_bar == o.pressure_bar:
        return ["## rinsekit's recommendation", "", "- Your choice is also the one rinsekit recommends.", ""]
    lines = ["## rinsekit's recommendation", "",
             f"- Recommended: {_option_line(rec, b.margin)}"]
    if o is not None:
        lines.append(f"- Your choice: {_option_line(o, b.margin)} — "
                     f"{o.result.point.flow_lpm / rec.result.point.flow_lpm:.1f}× the water, "
                     f"{o.result.hydraulic_kw / rec.result.hydraulic_kw:.1f}× the power")
    lines += ["- Your choice is the design below; set the nozzle menu back to \"recommend\" to use rinsekit's.", ""]
    return lines


def _size_table(d: Design) -> list[str]:
    """Flow of every stock size of the chosen type at the design pressure, in case
    the supplier does not have the exact one: pick another and fix it in the menu."""
    o, b = d.best, d.brief
    if o is None:
        return []
    per = o.nozzle_count
    area_rate = b.conveyor_speed_m_min * b.height_m
    faces = 2 if b.sides == 2 else 1
    lines = [f"## Other sizes of this nozzle at {o.pressure_bar:g} bar",
             "If the supplier does not have the chosen size, pick a size here and set it in the menu "
             "(rules.size): everything is recalculated.", "",
             "| Size | Code | L/min per nozzle | Total flow | Dose per face | Impact, farthest | Meets every rule |",
             "|---|---|---|---|---|---|---|"]
    for size in [x for x in nozzle_lines.sizes(o.family)
                 if x >= b.min_size and (b.max_size is None or x <= b.max_size)]:
        nz = _nozzle(o.family, size)
        q = nz.flow(o.pressure_bar)
        dose = per / faces * q / area_rate
        code = nozzle_lines.code(o.family, size)
        mark = " **← chosen**" if size == o.size else ""
        far, cav = weakest_impacts(b, nz, o.pressure_bar, _layouts(o.result))
        ok = dose >= b.target_dose * 0.999 and far >= b.target_impact
        if cav is not None:
            ok = ok and cav >= b.target_impact
        lines.append(f"| {size:g} | {code}{mark} | {q:.2f} | {q * per:.0f} L/min | {dose:.1f} L/m² | "
                     f"{far:.4f} bar | {'yes' if ok else 'no'} |")
    return lines + [""]


def best_conventional(d: Design) -> Option | None:
    """Cheapest passing option with ordinary flat-fan tips."""
    flat = [o for o in d.options if o.passes and not o.family.startswith("turbo")]
    return min(flat, key=lambda o: o.score, default=None)


def _conventional_section(d: Design) -> list[str]:
    o = best_conventional(d)
    if o is None or o is d.best:
        if o is None and any(not x.family.startswith("turbo") for x in d.options):
            return ["## With conventional flat-fan tips", "",
                    "- None of the flat-fan layouts meets every rule; see the reasons in the options table.", ""]
        return []
    r, m = o.result, d.brief.margin
    return [
        "## With conventional flat-fan tips (no rotary nozzles)",
        f"- Nozzle: {_nozzle_words(o)}, size {o.size:g} → code {o.code} (×{o.nozzle_count}), "
        f"{r.bars[0].flow_per_nozzle_lpm:.2f} L/min each at {o.pressure_bar:g} bar",
        f"- Bars: {len(r.bars)} {'oscillating' if o.oscillating else 'fixed'}, "
        f"{r.bars[0].layout.nozzle_count} nozzles each, spacing {r.bars[0].layout.spacing_m * 100:.1f} cm, "
        f"bar pipe {_pipe_name(r.bars[0].pipe.diameter_mm, d.brief.schedule)}"
        + (f", ≥ {math.ceil(o.strokes_per_min)} strokes/min" if o.oscillating else ""),
        f"- Pump: {r.point.flow_lpm * (1 + m):.1f} L/min at {r.point.pump_pressure_bar * (1 + m):.1f} bar "
        f"({r.point.pump_pressure_bar * (1 + m) * 14.5038:.0f} psi), "
        f"{pumps.suggest_pump_type(r.point.pump_pressure_bar * (1 + m))}",
        f"- Dose {o.dose:.1f} L/m² per face, impact at the farthest surface {o.impact_far_bar:.4f} bar; "
        f"{r.point.flow_lpm / d.best.result.point.flow_lpm:.1f}× the water and "
        f"{o.result.hydraulic_kw / d.best.result.hydraulic_kw:.1f}× the power of the chosen layout",
        "- Choose \"conventional tips\" in the nozzle menu (rules.nozzle_types = \"flat\") to make this the design.",
        "",
    ]


def _options_table(d: Design) -> list[str]:
    m = d.brief.margin
    lines = [
        "## Options considered (best of each nozzle type)",
        "| Nozzle type | Code | Nozzles | Nozzle pressure | Pump flow | Pump pressure | Power | Result |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for o in d.options:
        r = o.result
        lines.append(
            f"| {o.label} | {o.code} | {o.nozzle_count} | {o.pressure_bar:g} bar | "
            f"{r.point.flow_lpm * (1 + m):.0f} L/min | {r.point.pump_pressure_bar * (1 + m):.1f} bar | "
            f"{r.hydraulic_kw:.2f} kW | "
            + ("**chosen**" if o is d.best else ("ok" if o.passes else "; ".join(o.reasons))) + " |"
        )
    return lines + [""]


def station_toml(d: Design) -> str:
    """The chosen layout as a station file, to fine-tune with `rinsekit spray station`."""
    if d.best is None:
        return ""
    b, o = d.brief, d.best
    out = [f'name = "{b.name}"', "", "[part]", f"coverage_m = {b.height_m:g}",
           f"conveyor_speed_m_min = {b.conveyor_speed_m_min:g}"]
    if b.pitch_m:
        out.append(f"pitch_m = {b.pitch_m:g}")
    m = b.manual
    out += ["", "[manual_reference]", f"pressure_bar = {m.pressure_bar:g}", f"flow_lpm = {m.flow_lpm:g}",
            f"seconds_per_part = {m.seconds_per_part:g}", f"area_m2 = {m.area_m2:g}",
            f"spray_angle_deg = {m.spray_angle_deg:g}", f"distance_m = {m.distance_m:g}"]
    for br in o.result.bars:
        bar = br.bar
        out += ["", "[[bars]]", f'label = "{bar.label}"', f'face = "{bar.face}"', f'nozzle = "{o.spec}"',
                f"distance_m = {bar.distance_m:g}", f"tilt_deg = {bar.tilt_deg:g}",
                f"cross_tilt_deg = {bar.cross_tilt_deg:g}", f"count = {br.layout.nozzle_count}"]
        if bar.oscillating:
            out.append("oscillating = true")
    out += ["", "[pump]", 'kind = "design"', f"nozzle_pressure_bar = {o.pressure_bar:g}",
            f"margin = {b.margin:g}", f"efficiency = {b.pump_efficiency:g}"]
    if b.static_bar:
        out.append(f"static_bar = {b.static_bar:g}")
    out += ["", "[pipe]", f"length_m = {b.supply_length_m:g}", f"diameter_mm = {d.supply.diameter_mm:g}",
            f'material = "{b.supply_material}"', f"fittings_k = {b.supply_fittings_k:g}"]
    if b.cavity:
        out += ["", "[cavity]", f"width_m = {b.cavity.width_m:g}", f"depth_m = {b.cavity.depth_m:g}"]
    return "\n".join(out) + "\n"


# ---- diagram -----------------------------------------------------------------


@dataclass
class PhysicalPipe:
    face: str
    name: str
    nozzles: list[tuple[float, float]]  # (tilt along travel, tilt along the pipe) of each nozzle, in order
    positions_m: list[float]  # height of each nozzle, measured from the bottom edge of the part
    length_m: float
    spacing_m: float  # mean spacing, for the pipe sizing
    pipe: object | None  # manifold.ManifoldResult

    def describe(self) -> str:
        groups: dict[tuple[float, float], int] = {}
        for nz in self.nozzles:
            groups[nz] = groups.get(nz, 0) + 1
        parts = []
        for (tilt, cross), n in groups.items():
            if tilt:
                parts.append(f"{n} × {tilt:+g}° along travel")
            elif cross:
                parts.append(f"{n} × {cross:+g}° along the pipe")
            else:
                parts.append(f"{n} × straight")
        return ", ".join(parts)


def _footprint(d: Design, tilt: float) -> float:
    """Fan width at the nearest surface along the pipe for a jet tilted along travel."""
    angle = d.best.result.bars[0].bar.nozzle.spray_angle_deg
    return coverage.spray_width(d.brief.distance_min_m, angle, tilt)


def physical_pipes(d: Design) -> list[PhysicalPipe]:
    """Group the jet directions onto the rigid pipes of each side and place
    every nozzle so its fan lands on the part.

    With fewer pipes than directions, each direction tilted along travel gets a
    pipe and the nozzles tilted along the pipe are shared out between them.
    Nozzles of one direction keep their own layout: the end fans finish at the
    part edges. A nozzle tilted along the pipe is moved so its fan, shifted by
    distance × tan(tilt), stays inside the part.
    """
    from .manifold import size as size_bar

    o, b = d.best, d.brief
    out: list[PhysicalPipe] = []
    if o is None:
        return out
    H, dist = b.height_m, b.distance_min_m
    for face in _faces(b):
        bars = [br for br in o.result.bars if br.bar.face == face]
        n_p = b.pipes_per_side if 0 < b.pipes_per_side < len(bars) else len(bars)
        travel = [br for br in bars if br.bar.tilt_deg != 0][:n_p]
        rest = [br for br in bars if br not in travel]
        contents: list[list[tuple[tuple[float, float], float]]] = [[] for _ in range(n_p)]
        for i, br in enumerate(travel):
            n, sp = br.layout.nozzle_count, br.layout.spacing_m
            first = (H - (n - 1) * sp) / 2
            contents[i] += [((br.bar.tilt_deg, br.bar.cross_tilt_deg), first + k * sp) for k in range(n)]
        # nozzles tilted along the pipe (or straight ones that did not get a pipe of their own)
        leftovers = []
        for br in rest:
            n, sp = br.layout.nozzle_count, br.layout.spacing_m
            first = (H - (n - 1) * sp) / 2
            for k in range(n):
                centre = first + k * sp
                leftovers.append(((br.bar.tilt_deg, br.bar.cross_tilt_deg), centre))
        if travel:
            for k, (ang, centre) in enumerate(leftovers):
                contents[(len(travel) + k) % n_p].append((ang, centre))
        else:
            for k, (ang, centre) in enumerate(leftovers):
                contents[k % n_p].append((ang, centre))
        q = o.result.bars[0].flow_per_nozzle_lpm
        kk = o.result.bars[0].bar.nozzle.k
        for i, items in enumerate(contents):
            if not items:
                continue
            placed = [(ang, c) for ang, c in items if not (ang[0] == 0 and ang[1] != 0)]
            cross_items = [it for it in items if it[0][0] == 0 and it[0][1] != 0]
            for (tilt, cross), _ in cross_items:
                # the fan, shifted by distance × tan(tilt), must stay on the part;
                # within that, keep the nozzle as far as possible from the others
                w = _footprint(d, 0.0) / math.cos(math.radians(cross))
                shift = dist * math.tan(math.radians(cross))
                lo, hi = w / 2 - shift, max(w / 2, H - w / 2) - shift
                taken = [c for _, c in placed]
                steps = max(1, int((hi - lo) / 0.01))
                cands = [lo + (hi - lo) * k / steps for k in range(steps + 1)]
                pos = max(cands, key=lambda y: (min((abs(y - c) for c in taken), default=1.0),
                                                -abs(y + shift - H / 2)))
                placed.append(((tilt, cross), pos))
            placed.sort(key=lambda it: it[1])
            positions = [pos for _, pos in placed]
            nozzles_ = [ang for ang, _ in placed]
            n = len(positions)
            length = (positions[-1] - positions[0]) + 2 * 0.05
            spacing = (positions[-1] - positions[0]) / (n - 1) if n > 1 else 0.0
            pipe = size_bar(kk, n, max(spacing, 0.02), q, "end", b.schedule) if q > 0 else None
            name = f"pipe {i + 1}" + (f" ({face})" if b.sides == 2 else "")
            out.append(PhysicalPipe(face, name, nozzles_, positions, length, spacing, pipe))
    return out


def pipe_gaps(d: Design, pipes: list[PhysicalPipe]) -> list[str]:
    """Check that the fans of each angle still cover the part, and that no two
    nozzles sit on top of each other."""
    b = d.brief
    out = []
    for p in pipes:
        for tilt in {a for a, _ in p.nozzles if a}:
            pos = [y for (a, _), y in zip(p.nozzles, p.positions_m) if a == tilt]
            w = _footprint(d, tilt)
            if len(pos) > 1 and max(y2 - y1 for y1, y2 in zip(pos, pos[1:])) > w:
                out.append(f"{p.name}: the {tilt:+g}° fans leave gaps: add a nozzle or a pipe.")
        close = [y2 - y1 for y1, y2 in zip(p.positions_m, p.positions_m[1:]) if y2 - y1 < 0.04]
        if close:
            out.append(f"{p.name}: two nozzles less than 4 cm apart: mount them on a short tee or offset them.")
    return out


def diagram_svg(d: Design) -> str:
    with impact.attenuation(d.brief.air_attenuation_m):
        return _diagram_svg(d)


def _diagram_svg(d: Design) -> str:
    """A simple sketch of the chosen layout: top view of the conveyor with the
    pipes and the angle of every jet, and one pipe seen from the conveyor."""
    o, b = d.best, d.brief
    if o is None:
        return ""
    from html import escape

    r, m = o.result, b.margin
    pipes = physical_pipes(d)
    W, H = 940, 430
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="100%" '
           'font-family="system-ui, sans-serif" font-size="12" role="img" '
           'aria-label="Sketch of the rinse station">',
           '<defs><marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
           'orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#555"/></marker></defs>',
           f'<rect x="0" y="0" width="{W}" height="{H}" fill="#fff"/>']

    def t(x, y, txt, size=12, anchor="middle", weight="normal", fill="#222"):
        out.append(f'<text x="{x:.0f}" y="{y:.0f}" font-size="{size}" text-anchor="{anchor}" '
                   f'font-weight="{weight}" fill="{fill}">{escape(txt)}</text>')

    def fan(x0, y0, x1, y1, half, opacity=0.3):
        # a flat fan from (x0, y0) to a footprint of ±half around (x1, y1), perpendicular to the jet
        ang = math.atan2(y1 - y0, x1 - x0)
        nx, ny = -math.sin(ang) * half, math.cos(ang) * half
        out.append(f'<polygon points="{x0:.0f},{y0:.0f} {x1 + nx:.0f},{y1 + ny:.0f} {x1 - nx:.0f},{y1 - ny:.0f}" '
                   f'fill="#4a90d9" fill-opacity="{opacity}" stroke="#2f6db0" stroke-width="0.8"/>')

    # --- top view -------------------------------------------------------------
    t(300, 22, "Top view", 14, weight="bold")
    cx, cy = 330, 215
    s = 150.0  # px per metre
    stand = b.distance_min_m * s
    thick = max(0.15, b.distance_max_m - b.distance_min_m) * s
    plen = 1.2 * s
    sides = _faces(b)
    one_side = len(sides) == 1
    if one_side:
        cy = 250
    out.append(f'<rect x="60" y="{cy - thick / 2 - 12:.0f}" width="560" height="{thick + 24:.0f}" '
               'fill="#eef1f5" stroke="#c9ced6"/>')
    out.append(f'<line x1="70" y1="{cy:.0f}" x2="150" y2="{cy:.0f}" stroke="#555" stroke-width="2" '
               'marker-end="url(#ar)"/>')
    t(110, cy - 8, f"travel {b.conveyor_speed_m_min:g} m/min", 12)
    out.append(f'<rect x="{cx - plen / 2:.0f}" y="{cy - thick / 2:.0f}" width="{plen:.0f}" height="{thick:.0f}" '
               'fill="#d9b38c" stroke="#8a6a45"/>')
    t(cx, cy + thick / 2 - 6, "part", 12)
    if b.cavity:
        cw, cdp = b.cavity.width_m * s, min(b.cavity.depth_m * s, thick / 2)
        out.append(f'<rect x="{cx - cw / 2:.0f}" y="{cy - thick / 2:.0f}" width="{cw:.0f}" height="{cdp:.0f}" '
                   'fill="#f6eadc" stroke="#8a6a45" stroke-dasharray="3 2"/>')
    half_fan = 9.0
    pipe_xy = []
    for k, face in enumerate(sides):
        sign = -1 if k == 0 else 1
        face_y = cy + sign * thick / 2
        bar_y = face_y + sign * stand
        mine = [p for p in pipes if p.face == face]
        n = len(mine)
        gap = min(150.0, 440.0 / max(n, 1))
        for i, p in enumerate(mine):
            bx = cx + (i - (n - 1) / 2) * gap
            for tilt in sorted({a for a, _ in p.nozzles}):
                fx = bx + math.tan(math.radians(tilt)) * stand
                fan(bx, bar_y, fx, face_y, half_fan, 0.35 if tilt else 0.2)
            out.append(f'<circle cx="{bx:.0f}" cy="{bar_y:.0f}" r="8" fill="#2f6db0"/>')
            t(bx + 14, bar_y + 4, p.name.split(" (")[0], 12, "start", "bold")
            for j, line in enumerate(p.describe().split(", ")):
                t(bx + 8, bar_y + sign * (24 + 14 * j) + (4 if sign > 0 else 0), line, 11, "start")
            pipe_xy.append((bx, bar_y))
        if not one_side:
            t(60, face_y + sign * (stand + 4), f"side {'AB'[k]}", 12, "start", "bold")
    fy = cy - thick / 2
    x0 = cx + plen / 2 + 40
    out.append(f'<line x1="{x0:.0f}" y1="{fy:.0f}" x2="{x0:.0f}" y2="{fy - stand:.0f}" stroke="#888" '
               'stroke-dasharray="4 3"/>')
    t(x0 + 6, fy - stand / 2 + 4, f"{b.distance_min_m * 100:g} cm to the nearest surface", 11, "start")
    t(x0 + 6, fy - stand / 2 + 18, f"{b.distance_max_m * 100:g} cm to the bottom of the pocket"
      if b.cavity else f"{b.distance_max_m * 100:g} cm to the farthest", 11, "start")

    # pump and supply pipe
    px, py = 60, 395
    out.append(f'<rect x="{px}" y="{py - 22}" width="130" height="44" rx="6" fill="#fff4d6" stroke="#b58900"/>')
    t(px + 65, py - 4, "PUMP", 13, weight="bold")
    t(px + 65, py + 12, f"{r.point.flow_lpm * (1 + m):.0f} L/min @ {r.point.pump_pressure_bar * (1 + m):.1f} bar", 11)
    out.append(f'<line x1="{px + 130}" y1="{py}" x2="600" y2="{py}" stroke="#666" stroke-width="3"/>')
    t(420, py + 16, f"supply {_pipe_name(d.supply.diameter_mm, b.schedule)}", 11)
    top_pipes = [(x, y) for x, y in pipe_xy if y < cy]
    if top_pipes:
        hy = min(y for _, y in top_pipes) - 82
        hy = max(hy, 40)
        out.append(f'<polyline points="600,{py} 600,{hy:.0f} {min(x for x, _ in top_pipes):.0f},{hy:.0f}" '
                   'fill="none" stroke="#999" stroke-width="1.5"/>')
        for x, y in top_pipes:
            out.append(f'<line x1="{x:.0f}" y1="{hy:.0f}" x2="{x:.0f}" y2="{y - 8:.0f}" stroke="#999" stroke-width="1.5"/>')
    for x, y in pipe_xy:
        if y > cy:
            out.append(f'<line x1="{x:.0f}" y1="{py}" x2="{x:.0f}" y2="{y + 8:.0f}" stroke="#999" stroke-width="1.5"/>')

    # --- one pipe seen from the conveyor (to scale vertically) ------------------
    p0 = pipes[0]
    ox = 660
    t(790, 22, "Pipe 1, seen from the conveyor", 14, weight="bold")
    out.append('<clipPath id="sideview"><rect x="600" y="34" width="340" height="330"/></clipPath>')
    out.append('<g clip-path="url(#sideview)">')
    lo = min(0.0, p0.positions_m[0] - 0.05)
    hi = max(b.height_m, p0.positions_m[-1] + 0.05)
    hs = 280.0 / (hi - lo)
    base = 345.0  # svg y of the lowest point drawn
    def Y(h):  # height on the part → svg y
        return base - (h - lo) * hs
    top, bottom = Y(b.height_m), Y(0.0)
    part_x = ox + 150
    out.append(f'<rect x="{part_x}" y="{top:.0f}" width="70" height="{bottom - top:.0f}" fill="#d9b38c" stroke="#8a6a45"/>')
    out.append(f'<line x1="{ox + 40}" y1="{Y(p0.positions_m[-1] + 0.05):.0f}" x2="{ox + 40}" '
               f'y2="{Y(p0.positions_m[0] - 0.05):.0f}" stroke="#2f6db0" stroke-width="7" stroke-linecap="round"/>')
    for (tilt, cross), h in zip(p0.nozzles, p0.positions_m):
        y = Y(h)
        w = _footprint(d, tilt) / math.cos(math.radians(cross))
        centre = h + b.distance_min_m * math.tan(math.radians(cross))
        out.append(f'<polygon points="{ox + 44},{y:.0f} {part_x},{Y(centre + w / 2):.0f} {part_x},{Y(centre - w / 2):.0f}" '
                   f'fill="#4a90d9" fill-opacity="0.22" stroke="#2f6db0" stroke-width="0.8"/>')
        out.append(f'<circle cx="{ox + 44}" cy="{y:.0f}" r="4.5" fill="#1d4f86"/>')
        lab = f"{tilt:+g}° travel" if tilt else (f"{cross:+g}° along pipe" if cross else "straight")
        t(ox + 30, y + 4, lab, 10, "end")
    out.append("</g>")
    t(part_x + 35, bottom + 16, "part", 12)
    out.append(f'<line x1="{part_x + 85}" y1="{top:.0f}" x2="{part_x + 85}" y2="{bottom:.0f}" stroke="#888"/>')
    t(part_x + 90, (top + bottom) / 2, f"{b.height_m:g} m", 12, "start")
    t(ox + 40, Y(p0.positions_m[-1] + 0.05) - 8, f"pipe {p0.length_m * 100:.0f} cm", 11)
    waste = overspray(r.bars, b.height_m)
    info = [f"{len(p0.nozzles)} × {o.code} at {o.pressure_bar:g} bar",
            f"pipe {p0.pipe.nominal if p0.pipe else ''} sch {b.schedule}, {len(pipes)} pipes, fixed",
            f"water on the part: {100 - waste * 100:.0f} %",
            f"pump {r.point.flow_lpm * (1 + m):.0f} L/min @ {r.point.pump_pressure_bar * (1 + m):.1f} bar"]
    for i, line in enumerate(info):
        t(ox - 30, 378 + i * 15, line, 12, "start")
    out.append("</svg>")
    return "\n".join(out)

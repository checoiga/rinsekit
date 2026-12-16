"""A conveyor spray wash/rinse station: layout, hydraulics, power and the
comparison with manual pressure washing.

The comparison uses two figures that do not depend on how the water is
delivered, so a manual lance and a fixed manifold can be compared directly:

* rinse dose      litres of water per m² of part surface (L/m²)
* jet energy dose hydraulic energy at the nozzles per m² (kJ/m²) = Δp·Q·t / A

Both are averages. A person with a lance concentrates on dirty spots and
works closer than a fixed bar, so treat them as a first sizing criterion and
confirm with a test on real parts.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import math

from rinsekit.spray import cavity as cav_mod
from rinsekit.spray import manifold
from rinsekit.catalogs import altamira_tx, comet
from rinsekit.hydraulics import power, pumps, thermal
from rinsekit.spray import coverage, impact, nozzles
from rinsekit.spray.nozzles import Nozzle
from rinsekit.hydraulics.pipes import Pipe
from rinsekit.units import bar_to_pa, lpm_to_m3s


@dataclass
class Bar:
    label: str
    face: str
    nozzle: Nozzle
    distance_m: float
    tilt_deg: float = 0.0
    overlap: float = 0.3
    count: int | None = None  # None = choose automatically
    oscillating: bool = False  # bar moves along its length so few nozzles cover the gaps
    cross_tilt_deg: float = 0.0  # tilt along the bar, to reach cavity walls facing the bar ends
    feed: str = "end"  # where the bar pipe is fed: "end" or "center"
    schedule: str = "40"  # pipe schedule for the bar: "40" or "80" (thicker wall)
    bar_diameter_mm: float | None = None  # check a given bar; None = choose the size
    end_allowance_m: float = 0.05  # pipe beyond the end nozzles (caps, fittings)


@dataclass
class ManualReference:
    """How the part is cleaned today with a hand-held pressure washer."""

    pressure_bar: float
    flow_lpm: float
    seconds_per_part: float
    area_m2: float
    spray_angle_deg: float = 25.0  # lance nozzle (0 = red solid-stream tip)
    distance_m: float = 0.15  # farthest distance at which the lance still cleans
    fails_at_m: float | None = None  # distance at which it no longer cleans, if tested

    @property
    def threshold_impact_bar(self) -> tuple[float, float] | None:
        """Impact needed to clean: between the lance at fails_at_m and at distance_m."""
        if not self.fails_at_m:
            return None
        return (impact.peak_impact_bar(self.nozzle, self.pressure_bar, self.fails_at_m), self.peak_impact_bar)

    @property
    def nozzle(self) -> Nozzle:
        return nozzles.from_measurement(self.flow_lpm, self.pressure_bar, self.spray_angle_deg)

    @property
    def peak_impact_bar(self) -> float:
        return impact.peak_impact_bar(self.nozzle, self.pressure_bar, self.distance_m)

    @property
    def dose_l_per_m2(self) -> float:
        return self.flow_lpm * self.seconds_per_part / 60.0 / self.area_m2

    @property
    def energy_kj_per_m2(self) -> float:
        energy_j = bar_to_pa(self.pressure_bar) * lpm_to_m3s(self.flow_lpm) * self.seconds_per_part
        return energy_j / 1000.0 / self.area_m2


@dataclass
class Station:
    name: str
    coverage_m: float
    conveyor_speed_m_min: float
    bars: list[Bar]
    pump: pumps.PumpCurve | pumps.PositiveDisplacementPump | pumps.DutyRequest
    pump_efficiency: float = 0.6
    pipe: Pipe | None = None
    static_bar: float = 0.0
    pitch_m: float | None = None
    manual: ManualReference | None = None
    heating_target_c: float | None = None
    supply_temperature_c: float = 20.0
    makeup_fraction: float = 0.1
    cavity: cav_mod.Cavity | None = None
    max_part_temperature_c: float | None = None  # e.g. plastic parts that deform


@dataclass
class BarResult:
    bar: Bar
    layout: coverage.BarLayout
    flow_per_nozzle_lpm: float
    impact_per_nozzle_n: float
    peak_impact_bar: float  # on the part face, at distance / cos(tilt)
    pipe: manifold.ManifoldResult | None = None
    bar_length_m: float = 0.0

    @property
    def flow_lpm(self) -> float:
        return self.flow_per_nozzle_lpm * self.layout.nozzle_count


@dataclass
class FaceResult:
    face: str
    flow_lpm: float
    dose_l_per_m2: float
    energy_kj_per_m2: float


@dataclass
class CavitySurface:
    plane: str
    surface: str
    coverage: float
    worst_path_m: float
    peak_impact_bar: float  # at the worst reached point, by the bar that reaches it
    mean_incidence_deg: float


@dataclass
class StationResult:
    station: Station
    bars: list[BarResult]
    point: pumps.OperatingPoint
    faces: list[FaceResult]
    hydraulic_kw: float
    shaft_kw: float
    motor_hp: float
    parts_per_hour: float | None
    heating_once_through_kw: float | None
    heating_recirculated_kw: float | None
    cavity: list[CavitySurface] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def evaluate(st: Station) -> StationResult:
    layouts = []
    all_nozzles: list[Nozzle] = []
    for bar in st.bars:
        lay = coverage.layout_bar(
            st.coverage_m, bar.distance_m, bar.nozzle.spray_angle_deg, bar.overlap, bar.tilt_deg
        )
        if bar.count is not None:
            width = lay.footprint_width_m
            spacing = (st.coverage_m - width) / (bar.count - 1) if bar.count > 1 else 0.0
            lay = coverage.BarLayout(
                bar.count, spacing, width, 1.0 - spacing / width if bar.count > 1 else 0.0
            )
        layouts.append(lay)
        all_nozzles.extend([bar.nozzle] * lay.nozzle_count)

    design_mode = isinstance(st.pump, pumps.DutyRequest)
    if design_mode:
        p_noz = st.pump.nozzle_pressure_bar
        point = None  # set once the bar losses are known
    else:
        point = pumps.operating_point(st.pump, all_nozzles, st.pipe, st.static_bar)
        p_noz = point.nozzle_pressure_bar

    bar_results = [
        BarResult(
            bar,
            lay,
            bar.nozzle.flow(p_noz),
            nozzles.impact_force(bar.nozzle.flow(p_noz), p_noz),
            impact.peak_impact_bar(
                bar.nozzle, p_noz, bar.distance_m / math.cos(math.radians(bar.tilt_deg))
            )
            if p_noz > 0
            else 0.0,
        )
        for bar, lay in zip(st.bars, layouts)
    ]

    area_rate_m2_s = st.conveyor_speed_m_min / 60.0 * st.coverage_m
    faces: dict[str, float] = {}
    for br in bar_results:
        faces[br.bar.face] = faces.get(br.bar.face, 0.0) + br.flow_lpm
    face_results = [
        FaceResult(
            face,
            q,
            lpm_to_m3s(q) * 1000.0 / area_rate_m2_s,
            bar_to_pa(p_noz) * lpm_to_m3s(q) / area_rate_m2_s / 1000.0,
        )
        for face, q in faces.items()
    ]

    for br in bar_results:
        n = br.layout.nozzle_count
        br.bar_length_m = (n - 1) * br.layout.spacing_m + 2 * br.bar.end_allowance_m
        if br.flow_per_nozzle_lpm > 0:
            k = br.bar.nozzle.k
            if br.bar.bar_diameter_mm:
                br.pipe = manifold.solve(k, n, br.layout.spacing_m, br.bar.bar_diameter_mm,
                                         br.flow_per_nozzle_lpm, br.bar.feed)
            else:
                br.pipe = manifold.size(k, n, br.layout.spacing_m, br.flow_per_nozzle_lpm,
                                        br.bar.feed, br.bar.schedule)

    if design_mode:
        q_total = sum(br.flow_lpm for br in bar_results)
        bar_drop = max((br.pipe.pressure_drop_bar for br in bar_results if br.pipe), default=0.0)
        pipe_loss = st.pipe.loss_bar(q_total) if st.pipe else 0.0
        point = pumps.OperatingPoint(q_total, p_noz + bar_drop + pipe_loss + st.static_bar, p_noz, pipe_loss)

    hyd = power.hydraulic_power_kw(point.flow_lpm, point.pump_pressure_bar)
    shaft = power.shaft_power_kw(point.flow_lpm, point.pump_pressure_bar, st.pump_efficiency)
    try:
        motor = power.select_motor_hp(shaft) if shaft > 0 else 0.0
    except ValueError:  # beyond the standard motor table
        motor = math.inf

    heat_once = heat_recirc = None
    if st.heating_target_c is not None:
        dt = st.heating_target_c - st.supply_temperature_c
        heat_once = thermal.heating_power_kw(point.flow_lpm, dt)
        heat_recirc = thermal.recirculated_heating_kw(point.flow_lpm, st.makeup_fraction, dt)

    cavity_results = _cavity(st, p_noz) if st.cavity is not None else []

    result = StationResult(
        station=st,
        bars=bar_results,
        point=point,
        faces=face_results,
        hydraulic_kw=hyd,
        shaft_kw=shaft,
        motor_hp=motor,
        parts_per_hour=(st.conveyor_speed_m_min * 60.0 / st.pitch_m if st.pitch_m else None),
        heating_once_through_kw=heat_once,
        heating_recirculated_kw=heat_recirc,
        cavity=cavity_results,
    )
    result.warnings = _warnings(result)
    return result


def _cavity(st: Station, p_noz: float) -> list[CavitySurface]:
    """Coverage of the cavity in the travel plane (bars tilted along travel)
    and in the bar plane (spray spread along the bar)."""
    planes = {
        "travel": [
            cav_mod.Spray(b.tilt_deg, b.nozzle.in_plane_spread_deg, b.distance_m, b.label)
            for b in st.bars
        ],
        "bar": [
            cav_mod.Spray(
                b.cross_tilt_deg,
                b.nozzle.spray_angle_deg
                if b.nozzle.pattern != "solid_stream"
                else 2 * b.nozzle.jet_half_angle_deg,
                b.distance_m / math.cos(math.radians(b.tilt_deg)),
                b.label,
            )
            for b in st.bars
        ],
    }
    # Travel-plane geometry uses the path length along the cross tilt too.
    for sp, b in zip(planes["travel"], st.bars):
        sp.standoff_m = b.distance_m / math.cos(math.radians(b.cross_tilt_deg))
    out: list[CavitySurface] = []
    for plane, sprays in planes.items():
        res = cav_mod.analyse(st.cavity, sprays)
        for name, sr in res.items():
            if plane == "bar" and name != "bottom":
                name = "bar-end wall " + ("A" if name.startswith("upstream") else "B")
            worst = sr.worst_point
            peak = 0.0
            if worst is not None and p_noz > 0:
                nz = st.bars[worst.spray_index].nozzle
                peak = impact.peak_impact_bar(nz, p_noz, worst.path_m)
            out.append(
                CavitySurface(plane, name, sr.coverage, sr.worst_path_m, peak, sr.mean_incidence_deg)
            )
    return out


def _warnings(r: StationResult) -> list[str]:
    st = r.station
    out: list[str] = []
    p = r.point.nozzle_pressure_bar

    if r.point.flow_lpm == 0:
        out.append("The pump cannot reach the pressure the system needs: no flow.")
    for br in r.bars:
        if br.pipe is not None:
            out += [f"{br.bar.label}: {w}" for w in br.pipe.warnings]
            if br.bar.bar_diameter_mm and br.pipe.flow_variation > 0.05:
                out.append(
                    f"{br.bar.label}: the {br.bar.bar_diameter_mm:g} mm bar gives {br.pipe.flow_variation:.0%} "
                    "difference between nozzles (aim for ≤ 5 %)."
                )
            if br.bar.bar_diameter_mm and br.pipe.inlet_velocity_m_s > 5.0:
                out.append(
                    f"{br.bar.label}: {br.pipe.inlet_velocity_m_s:.1f} m/s at the bar inlet is high "
                    "(noise, erosion): use a larger bar or feed it in the centre."
                )
        if br.layout.nozzle_count > 1 and br.layout.overlap_fraction < 0 and not br.bar.oscillating:
            out.append(
                f"{br.bar.label}: gaps of {-br.layout.overlap_fraction * br.layout.footprint_width_m * 100:.1f} cm "
                "between footprints. Add nozzles or make the bar oscillate."
            )
        mx = br.bar.nozzle.max_pressure_bar
        if mx is not None and p > mx:
            out.append(f"{br.bar.label}: {p:.0f} bar exceeds the nozzle rating of {mx:.0f} bar.")
    if st.pipe is not None:
        if st.pipe.rated_pressure_bar is not None and r.point.pump_pressure_bar > st.pipe.rated_pressure_bar:
            out.append(
                f"Pump pressure {r.point.pump_pressure_bar:.0f} bar exceeds the pipe rating "
                f"of {st.pipe.rated_pressure_bar:.0f} bar."
            )
        v = st.pipe.velocity(r.point.flow_lpm)
        if v > 3.0:
            out.append(f"Pipe velocity {v:.1f} m/s is high (>3 m/s): consider a larger diameter.")
        if r.point.pump_pressure_bar > 0 and r.point.pipe_loss_bar > 0.1 * r.point.pump_pressure_bar:
            out.append(
                f"Pipe losses take {r.point.pipe_loss_bar / r.point.pump_pressure_bar:.0%} "
                "of the pump pressure."
            )
    if isinstance(st.pump, pumps.PositiveDisplacementPump) and r.point.flow_lpm < st.pump.flow_lpm * 0.999:
        out.append(
            f"Nozzles are too small for the pump: {st.pump.flow_lpm - r.point.flow_lpm:.1f} L/min "
            "would go through the unloader. Use larger nozzles or more of them."
        )
    if st.max_part_temperature_c is not None:
        water_c = st.heating_target_c if st.heating_target_c is not None else st.supply_temperature_c
        if water_c > st.max_part_temperature_c:
            out.append(
                f"Water at {water_c:.0f} °C exceeds the part limit of "
                f"{st.max_part_temperature_c:.0f} °C: the part may deform. Rinse cold and rely "
                "on chemistry, soak time and jet impact instead."
            )
    for c in r.cavity:
        if c.coverage < 0.9:
            msg = f"Cavity {c.surface} ({c.plane} plane): only {c.coverage:.0%} reached."
            if c.plane == "travel" and "wall" in c.surface and st.cavity is not None:
                lo, hi = cav_mod.suggest_tilts(st.cavity)
                msg += (
                    f" Add bars tilted about {hi:+.0f}° and {lo:+.0f}° along travel "
                    f"(no more than ±{st.cavity.max_tilt_full_wall_deg:.0f}° to reach the bottom corner)."
                )
            out.append(msg)
    if st.manual is not None:
        # Nozzle pressure only matters through the impact it produces on the
        # part: a closer, concentrated jet can beat a stronger lance held far away.
        impact_low = any(br.peak_impact_bar < 0.5 * st.manual.peak_impact_bar for br in r.bars)
        if p < 0.5 * st.manual.pressure_bar and impact_low:
            msg = (
                f"Nozzle pressure {p:.0f} bar is {p / st.manual.pressure_bar:.0%} of the manual "
                f"{st.manual.pressure_bar:.0f} bar. Grease films need jet pressure, not only "
                "energy per m²."
            )
            if isinstance(st.pump, pumps.PositiveDisplacementPump):
                target = min(st.manual.pressure_bar, 0.9 * st.pump.max_pressure_bar)
                count = sum(br.layout.nozzle_count for br in r.bars)
                size = nozzles.pressure_washer_size_for(st.pump.flow_lpm / count, target)
                msg += (
                    f" With {count} nozzles, size ≈ {size:.2f} would give ~{target:.0f} bar; "
                    "or use fewer nozzles (wider spacing, rotary or oscillating bars)."
                )
            out.append(msg)
        ref = st.manual.peak_impact_bar
        weak_bars = [br.bar.label for br in r.bars if br.peak_impact_bar < 0.5 * ref]
        if weak_bars:
            out.append(
                f"Peak impact on the face is below half of the manual lance "
                f"({ref:.2f} bar at {st.manual.distance_m * 100:.0f} cm) for: {', '.join(weak_bars)}."
            )
        weak_cav = [f"{c.surface} ({c.plane})" for c in r.cavity if c.coverage > 0 and c.peak_impact_bar < 0.5 * ref]
        if weak_cav:
            out.append(
                "Peak impact at the farthest point of the cavity is below half of the manual lance for: "
                + ", ".join(weak_cav)
                + ". Consider rotary nozzles or a shorter stand-off."
            )
        for f in r.faces:
            dose_ratio = f.dose_l_per_m2 / st.manual.dose_l_per_m2
            energy_ratio = f.energy_kj_per_m2 / st.manual.energy_kj_per_m2
            if energy_ratio < 0.8:
                out.append(
                    f"Face '{f.face}': jet energy is {energy_ratio:.0%} of manual washing; "
                    "expect worse cleaning unless heat or chemistry make up for it."
                )
            if dose_ratio < 0.8:
                out.append(f"Face '{f.face}': rinse water is {dose_ratio:.0%} of manual washing.")
    return out


# ---- loading ----------------------------------------------------------------


def _pump_from_dict(d: dict) -> pumps.PumpCurve | pumps.PositiveDisplacementPump | pumps.DutyRequest:
    kind = d.get("kind", "curve")
    name = d.get("name", kind)
    if kind == "design":
        return pumps.DutyRequest(float(d["nozzle_pressure_bar"]), float(d.get("margin", 0.10)))
    if kind == "curve":
        if "points_lpm_bar" in d:
            return pumps.PumpCurve(name, [tuple(p) for p in d["points_lpm_bar"]])
        return pumps.PumpCurve.from_head(name, [tuple(p) for p in d["points_lpm_m"]])
    if kind == "plunger":
        return pumps.PositiveDisplacementPump(name, float(d["flow_lpm"]), float(d["max_pressure_bar"]))
    raise ValueError(f"Unknown pump kind {kind!r}")


def from_dict(cfg: dict) -> Station:
    part = cfg["part"]
    bars = [
        Bar(
            label=b.get("label", f"bar {i + 1}"),
            face=b.get("face", "front"),
            nozzle=nozzles.parse(b["nozzle"]),
            distance_m=float(b["distance_m"]),
            tilt_deg=float(b.get("tilt_deg", 0.0)),
            overlap=float(b.get("overlap", 0.3)),
            count=int(b["count"]) if "count" in b else None,
            feed=b.get("feed", "end"),
            schedule=str(b.get("schedule", "40")),
            bar_diameter_mm=float(b["bar_diameter_mm"]) if b.get("bar_diameter_mm") else None,
            end_allowance_m=float(b.get("end_allowance_m", 0.05)),
            oscillating=bool(b.get("oscillating", False)),
            cross_tilt_deg=float(b.get("cross_tilt_deg", 0.0)),
        )
        for i, b in enumerate(cfg["bars"])
    ]
    pump_cfg = cfg["pump"]
    pipe = Pipe(**cfg["pipe"]) if "pipe" in cfg else None
    manual = ManualReference(**cfg["manual_reference"]) if "manual_reference" in cfg else None
    cavity = cav_mod.Cavity(**cfg["cavity"]) if "cavity" in cfg else None
    heat = cfg.get("heating", {})
    return Station(
        name=cfg.get("name", "station"),
        coverage_m=float(part["coverage_m"]),
        conveyor_speed_m_min=float(part["conveyor_speed_m_min"]),
        pitch_m=part.get("pitch_m"),
        bars=bars,
        pump=_pump_from_dict(pump_cfg),
        pump_efficiency=float(pump_cfg.get("efficiency", 0.6)),
        static_bar=float(pump_cfg.get("static_bar", 0.0)),
        pipe=pipe,
        manual=manual,
        heating_target_c=heat.get("target_c"),
        supply_temperature_c=float(heat.get("supply_c", 20.0)),
        makeup_fraction=float(heat.get("makeup_fraction", 0.1)),
        cavity=cavity,
        max_part_temperature_c=part.get("max_temperature_c"),
    )


def load(path: str | Path) -> Station:
    with open(path, "rb") as fh:
        return from_dict(tomllib.load(fh))


# ---- report -----------------------------------------------------------------


def report(r: StationResult, catalog: bool = True) -> str:
    st = r.station
    lines = [f"# {st.name}", ""]
    lines.append(
        f"Coverage {st.coverage_m:.2f} m at {st.conveyor_speed_m_min:.2f} m/min"
        + (f"  →  {r.parts_per_hour:.0f} parts/h" if r.parts_per_hour else "")
    )
    lines.append("")
    lines.append("## Bars")
    for br in r.bars:
        lay = br.layout
        lines.append(
            f"- {br.bar.label} [{br.bar.face}]: {lay.nozzle_count} × {br.bar.nozzle.name} "
            f"at {br.bar.distance_m * 100:.0f} cm, tilt {br.bar.tilt_deg:.0f}°"
            + (f", cross tilt {br.bar.cross_tilt_deg:.0f}°" if br.bar.cross_tilt_deg else "")
            + f", spacing {lay.spacing_m * 100:.1f} cm, footprint {lay.footprint_width_m * 100:.1f} cm, "
            + (
                f"gaps of {(lay.spacing_m - lay.footprint_width_m) * 100:.1f} cm swept by oscillation"
                if br.bar.oscillating and lay.overlap_fraction < 0
                else f"overlap {lay.overlap_fraction:.0%}" + (", oscillating" if br.bar.oscillating else "")
            )
        )
        if br.pipe is not None:
            first = br.layout.footprint_width_m / 2
            size = (f"{br.pipe.nominal} sch {br.bar.schedule} ({br.pipe.diameter_mm:g} mm)"
                    if br.pipe.nominal else f"{br.pipe.diameter_mm:g} mm")
            lines.append(
                f"  - bar pipe {size}, {br.bar.feed}-fed, length {br.bar_length_m * 100:.0f} cm; "
                f"first and last nozzle {first * 100:.1f} cm inside the part edges"
                + (f" (aimed {br.bar.cross_tilt_deg:+.0f}° along the bar: shift the bar "
                   f"{br.bar.distance_m * math.tan(math.radians(abs(br.bar.cross_tilt_deg))) * 100:.0f} cm)"
                   if br.bar.cross_tilt_deg else "")
            )
            lines.append(
                f"  - inlet {br.pipe.inlet_flow_lpm:.1f} L/min at {br.pipe.inlet_velocity_m_s:.1f} m/s, "
                f"{br.pipe.pressure_drop_bar:.2f} bar lost along the bar, "
                f"{br.pipe.flow_variation:.1%} flow difference between nozzles"
            )
            if br.bar.oscillating and br.layout.nozzle_count > 1:
                lines.append(
                    f"  - oscillation stroke ≥ {br.layout.spacing_m * 100:.0f} cm (one nozzle spacing) so each "
                    "nozzle reaches where the next one starts"
                )
        lines.append(
            f"  - {br.flow_per_nozzle_lpm:.2f} L/min, {br.impact_per_nozzle_n:.1f} N per nozzle, "
            f"peak impact {br.peak_impact_bar:.3f} bar on the face"
        )
    lines.append("")
    if isinstance(st.pump, pumps.DutyRequest):
        m = st.pump.margin
        q, p = r.point.flow_lpm, r.point.pump_pressure_bar
        q_ask, p_ask = q * (1 + m), p * (1 + m)
        lines += [
            "## Pump to look for",
            f"- **Flow: {q_ask:.1f} L/min** ({q_ask / 3.78541:.1f} gpm, {q_ask * 0.06:.2f} m³/h)",
            f"- **Pressure: {p_ask:.1f} bar** ({p_ask * 14.5038:.0f} psi, {p_ask * 10.2:.0f} m of head) at the pump outlet",
            f"- Includes a {m:.0%} margin over the calculated {q:.1f} L/min at {p:.1f} bar: "
            f"{r.point.nozzle_pressure_bar:g} bar at the nozzles"
            + (f" + {p - r.point.nozzle_pressure_bar - r.point.pipe_loss_bar - st.static_bar:.2f} bar along the bars"
               if p - r.point.nozzle_pressure_bar - r.point.pipe_loss_bar - st.static_bar > 0.005 else "")
            + (f" + {r.point.pipe_loss_bar:.2f} bar in the pipe" if st.pipe else "")
            + (f" + {st.static_bar:.2f} bar static" if st.static_bar else ""),
            f"- Power: {r.hydraulic_kw * (1 + m) ** 2:.2f} kW hydraulic → motor ≈ "
            f"{power.select_motor_hp(r.shaft_kw * (1 + m) ** 2):g} HP at {st.pump_efficiency:.0%} pump efficiency",
            f"- Suggested type: {pumps.suggest_pump_type(p_ask)}",
            "- Choose a pump whose curve passes through or just above this point; a variable "
            "speed drive lets you trim it on site.",
            "",
        ]
        if catalog:
            lines += ["#" + ln if ln.startswith("## ") else ln
                      for ln in altamira_tx.render_candidates(q_ask, p_ask, r.point.nozzle_pressure_bar)
                      + comet.render_candidates(q_ask, p_ask)]
    lines.append("## Operating point")
    pump_name = st.pump.name
    lines.append(f"- Pump: {pump_name}")
    lines.append(f"- Flow: {r.point.flow_lpm:.1f} L/min")
    lines.append(
        f"- Pressure: {r.point.pump_pressure_bar:.1f} bar at the pump, "
        f"{r.point.nozzle_pressure_bar:.1f} bar at the nozzles "
        f"(pipe loss {r.point.pipe_loss_bar:.2f} bar)"
    )
    lines.append(
        f"- Power: {r.hydraulic_kw:.2f} kW hydraulic, {r.shaft_kw:.2f} kW shaft "
        f"(η = {st.pump_efficiency:.0%}), motor ≥ {r.motor_hp:g} HP"
    )
    lines.append("")
    lines.append("## Cleaning dose per face")
    header = "| Face | Flow L/min | Water L/m² | Jet energy kJ/m² |"
    lines += [header, "|---|---|---|---|"]
    for f in r.faces:
        lines.append(f"| {f.face} | {f.flow_lpm:.1f} | {f.dose_l_per_m2:.1f} | {f.energy_kj_per_m2:.1f} |")
    if st.manual:
        m = st.manual
        lines.append(
            f"| manual reference | {m.flow_lpm:.1f} | {m.dose_l_per_m2:.1f} | {m.energy_kj_per_m2:.1f} |"
        )
        lines.append("")
        lines.append(
            f"Manual lance peak impact: {m.peak_impact_bar:.4f} bar "
            f"({m.spray_angle_deg:.0f}° at {m.distance_m * 100:.0f} cm)"
        )
    if r.cavity:
        c0 = st.cavity
        lines.append("")
        lines.append(f"## Cavity {c0.width_m * 100:.0f} cm wide × {c0.depth_m * 100:.0f} cm deep")
        lines += [
            "| Plane | Surface | Reached | Farthest path cm | Peak impact there, bar | Mean incidence |",
            "|---|---|---|---|---|---|",
        ]
        for c in r.cavity:
            path = f"{c.worst_path_m * 100:.0f}" if math.isfinite(c.worst_path_m) else "—"
            inc = f"{c.mean_incidence_deg:.0f}°" if math.isfinite(c.mean_incidence_deg) else "—"
            lines.append(
                f"| {c.plane} | {c.surface} | {c.coverage:.0%} | {path} | {c.peak_impact_bar:.3f} | {inc} |"
            )
    if r.heating_once_through_kw is not None:
        lines.append("")
        lines.append("## Heating")
        lines.append(
            f"- To {st.heating_target_c:.0f} °C once-through: {r.heating_once_through_kw:.1f} kW"
        )
        lines.append(
            f"- With recirculation ({st.makeup_fraction:.0%} make-up): "
            f"{r.heating_recirculated_kw:.1f} kW plus tank losses"
        )
    if r.warnings:
        lines.append("")
        lines.append("## Warnings")
        lines += [f"- {w}" for w in r.warnings]
    return "\n".join(lines)


def summary_row(r: StationResult) -> dict[str, str]:
    """Key figures of one design, for side-by-side comparison."""
    cav = {c.surface + "/" + c.plane: c for c in r.cavity}
    bottom = cav.get("bottom/travel")
    walls = [c for c in r.cavity if "wall" in c.surface]
    min_wall_cov = min((c.coverage for c in walls), default=float("nan"))
    face = r.faces[0] if r.faces else None
    return {
        "design": r.station.name,
        "nozzles": str(sum(b.layout.nozzle_count for b in r.bars)),
        "flow L/min": f"{r.point.flow_lpm:.0f}",
        "nozzle bar": f"{r.point.nozzle_pressure_bar:.0f}",
        "motor HP": f"{r.motor_hp:g}",
        "water L/m²": f"{face.dose_l_per_m2:.0f}" if face else "—",
        "energy kJ/m²": f"{face.energy_kj_per_m2:.0f}" if face else "—",
        "peak on face, bar": f"{max(b.peak_impact_bar for b in r.bars):.3f}",
        "peak at cavity bottom, bar": f"{bottom.peak_impact_bar:.3f}" if bottom else "—",
        "worst wall reached": f"{min_wall_cov:.0%}" if walls else "—",
        "warnings": str(len(r.warnings)),
    }


def comparison_table(results: list[StationResult]) -> str:
    rows = [summary_row(r) for r in results]
    keys = list(rows[0])
    lines = ["| " + " | ".join(keys) + " |", "|" + "---|" * len(keys)]
    lines += ["| " + " | ".join(row[k] for k in keys) + " |" for row in rows]
    manual = next((r.station.manual for r in results if r.station.manual), None)
    if manual:
        lines.append("")
        lines.append(
            f"Manual lance: {manual.pressure_bar:.0f} bar, {manual.dose_l_per_m2:.0f} L/m², "
            f"{manual.energy_kj_per_m2:.0f} kJ/m², peak {manual.peak_impact_bar:.4f} bar "
            f"at {manual.distance_m * 100:.0f} cm"
        )
    return "\n".join(lines)

"""Nozzles: flow versus pressure, catalogue codes, jet velocity and impact.

Every hydraulic nozzle follows Q = K·√P closely, so a nozzle is fully
described by one reference point (flow at a reference pressure) plus its
spray angle and pattern.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from rinsekit.units import (
    WATER_DENSITY,
    bar_to_pa,
    gpm_to_lpm,
    lpm_to_m3s,
    psi_to_bar,
)

# ISO 10625 agricultural flat-fan sizes: nominal flow in L/min at 3 bar.
ISO_AGRICULTURAL_LPM_AT_3BAR = {
    "01": 0.39,
    "015": 0.59,
    "02": 0.79,
    "025": 0.98,
    "03": 1.18,
    "04": 1.58,
    "05": 1.97,
    "06": 2.37,
    "08": 3.16,
    "10": 3.94,
    "15": 5.91,
    "20": 7.89,
}

# Pressure-washer nozzle "size" numbers are the flow in US gal/min at 4000 psi.
PRESSURE_WASHER_REF_BAR = psi_to_bar(4000.0)


@dataclass(frozen=True)
class Nozzle:
    """A spray nozzle defined by one flow/pressure point.

    pattern:
        "flat_fan"      a sheet: spray_angle_deg wide, thickness_angle_deg thin
        "full_cone"     a cone filled with droplets, spray_angle_deg wide
        "solid_stream"  a 0° jet
        "rotary"        a solid jet spun around a cone of spray_angle_deg
                        ("turbo" nozzles): it strikes like a solid stream but
                        sweeps the area of a cone

    jet_half_angle_deg: divergence of a solid jet (solid_stream and rotary).
    thickness_angle_deg: full thickness angle of a flat-fan sheet.
    Both are typical values; calibrate them with a test if the result matters.
    """

    name: str
    flow_ref_lpm: float
    pressure_ref_bar: float
    spray_angle_deg: float
    pattern: str = "flat_fan"
    max_pressure_bar: float | None = None
    jet_half_angle_deg: float = 1.5  # a "0°" jet still opens: ~3° cone (field observation)
    thickness_angle_deg: float = 5.0  # fits Spraying Systems' unit impact table at 12 in (15°–80°)

    PATTERNS = ("flat_fan", "full_cone", "solid_stream", "rotary")

    def __post_init__(self) -> None:
        if self.flow_ref_lpm <= 0 or self.pressure_ref_bar <= 0:
            raise ValueError("Reference flow and pressure must be positive")
        if not 0 <= self.spray_angle_deg < 180:
            raise ValueError(f"Spray angle out of range: {self.spray_angle_deg}")
        if self.pattern not in self.PATTERNS:
            raise ValueError(f"Unknown pattern {self.pattern!r}; use one of {self.PATTERNS}")

    @property
    def in_plane_spread_deg(self) -> float:
        """Spread of the spray in the plane perpendicular to the fan, i.e. along
        the conveyor travel for a fan whose sheet lies along the bar."""
        if self.pattern == "flat_fan":
            return self.thickness_angle_deg
        if self.pattern == "solid_stream":
            return 2.0 * self.jet_half_angle_deg
        return self.spray_angle_deg  # cones and rotary spread in every plane

    @property
    def k(self) -> float:
        """Flow coefficient K in L/min per √bar."""
        return self.flow_ref_lpm / math.sqrt(self.pressure_ref_bar)

    def flow(self, pressure_bar: float) -> float:
        """Flow in L/min at a given pressure drop across the nozzle."""
        if pressure_bar < 0:
            raise ValueError("Pressure must not be negative")
        return self.k * math.sqrt(pressure_bar)

    def pressure_for_flow(self, flow_lpm: float) -> float:
        """Pressure in bar needed to push flow_lpm through this nozzle."""
        return (flow_lpm / self.k) ** 2


def iso_agricultural(size: str, spray_angle_deg: float = 110.0) -> Nozzle:
    """Agricultural flat-fan nozzle by ISO size code, e.g. "04" (red)."""
    if size not in ISO_AGRICULTURAL_LPM_AT_3BAR:
        raise ValueError(
            f"Unknown ISO size {size!r}; known: {sorted(ISO_AGRICULTURAL_LPM_AT_3BAR)}"
        )
    return Nozzle(
        name=f"ISO {size} {spray_angle_deg:.0f}°",
        flow_ref_lpm=ISO_AGRICULTURAL_LPM_AT_3BAR[size],
        pressure_ref_bar=3.0,
        spray_angle_deg=spray_angle_deg,
        max_pressure_bar=10.0,
    )


def pressure_washer(code: str) -> Nozzle:
    """High-pressure nozzle from the usual 5-digit code, e.g. "25030".

    The first two digits are the spray angle (00 is a solid stream) and the
    last three are the size ×10: "25030" is 25° and size 3.0, which means
    3.0 US gal/min at 4000 psi.
    """
    match = re.fullmatch(r"(\d{2})(\d{3})", code)
    if not match:
        raise ValueError(f"Expected a 5-digit code like '25030', got {code!r}")
    angle = float(match.group(1))
    size = int(match.group(2)) / 10.0
    if size <= 0:
        raise ValueError(f"Nozzle size must be positive in {code!r}")
    return Nozzle(
        name=f"HP {code}",
        flow_ref_lpm=gpm_to_lpm(size),
        pressure_ref_bar=PRESSURE_WASHER_REF_BAR,
        spray_angle_deg=angle,
        pattern="solid_stream" if angle == 0 else "flat_fan",
        max_pressure_bar=psi_to_bar(5000.0),
    )


def rotary(size_code: str, cone_angle_deg: float = 20.0) -> Nozzle:
    """Rotary "turbo" nozzle. Sized like pressure-washer nozzles: "030" is
    size 3.0 (US gal/min at 4000 psi). Typical cone angles are 15–25°."""
    if not re.fullmatch(r"\d{3}", size_code):
        raise ValueError(f"Expected a 3-digit size like '030', got {size_code!r}")
    size = int(size_code) / 10.0
    if size <= 0:
        raise ValueError("Nozzle size must be positive")
    return Nozzle(
        name=f"turbo {size_code} {cone_angle_deg:.0f}°",
        flow_ref_lpm=gpm_to_lpm(size),
        pressure_ref_bar=PRESSURE_WASHER_REF_BAR,
        spray_angle_deg=cone_angle_deg,
        pattern="rotary",
        max_pressure_bar=psi_to_bar(4000.0),
    )


def pressure_washer_size_for(flow_lpm: float, pressure_bar: float) -> float:
    """Pressure-washer nozzle size that passes flow_lpm at pressure_bar.

    Inverse of pressure_washer(): size = flow in US gal/min at 4000 psi.
    Round to the nearest size your supplier stocks.
    """
    if flow_lpm <= 0 or pressure_bar <= 0:
        raise ValueError("Flow and pressure must be positive")
    flow_at_ref = flow_lpm * math.sqrt(PRESSURE_WASHER_REF_BAR / pressure_bar)
    return flow_at_ref / gpm_to_lpm(1.0)


def from_orifice(
    diameter_mm: float,
    spray_angle_deg: float,
    discharge_coefficient: float = 0.8,
    pattern: str = "flat_fan",
) -> Nozzle:
    """Estimate a nozzle from its orifice diameter, for unmarked nozzles.

    Q = Cd · A · √(2ΔP/ρ). Cd is typically 0.6–0.9; measure the real flow with
    a bucket and a stopwatch whenever possible.
    """
    area = math.pi * (diameter_mm / 1000.0) ** 2 / 4.0
    p_ref = 1.0
    q_m3s = discharge_coefficient * area * math.sqrt(2.0 * bar_to_pa(p_ref) / WATER_DENSITY)
    return Nozzle(
        name=f"orifice Ø{diameter_mm:g} mm",
        flow_ref_lpm=q_m3s * 60_000.0,
        pressure_ref_bar=p_ref,
        spray_angle_deg=spray_angle_deg,
        pattern=pattern,
    )


def from_measurement(flow_lpm: float, pressure_bar: float, spray_angle_deg: float) -> Nozzle:
    """A nozzle characterised by a field measurement (bucket + gauge)."""
    return Nozzle(
        name=f"measured {flow_lpm:g} L/min @ {pressure_bar:g} bar",
        flow_ref_lpm=flow_lpm,
        pressure_ref_bar=pressure_bar,
        spray_angle_deg=spray_angle_deg,
        pattern="solid_stream" if spray_angle_deg == 0 else "flat_fan",
    )


def parse(spec: str) -> Nozzle:
    """Build a nozzle from a short text spec.

    "hp:25030"         pressure-washer code
    "turbo:030:20"     rotary nozzle, size 3.0, 20° cone
    "iso:04"           ISO agricultural size, 110°
    "iso:04:80"        ISO size with a spray angle
    "orifice:1.2:40"   orifice diameter in mm and spray angle
    "measured:3.1:5:65"  flow L/min, pressure bar, spray angle
    "vj:25:6"          VeeJet 25°, size 6 (= capacity 06, 0.6 gpm at 40 psi)
    "meg:15:4"         WashJet MEG 15°, size 4 (= capacity 04)
    """
    kind, _, rest = spec.partition(":")
    parts = rest.split(":") if rest else []
    if kind == "hp" and len(parts) == 1:
        return pressure_washer(parts[0])
    if kind == "turbo" and len(parts) in (1, 2):
        angle = float(parts[1]) if len(parts) == 2 else 20.0
        return rotary(parts[0], angle)
    if kind == "iso" and len(parts) in (1, 2):
        angle = float(parts[1]) if len(parts) == 2 else 110.0
        return iso_agricultural(parts[0], angle)
    if kind == "orifice" and len(parts) == 2:
        return from_orifice(float(parts[0]), float(parts[1]))
    if kind in ("vj", "meg") and len(parts) == 2:
        from . import lines  # VeeJet / WashJet MEG: angle and size (gpm at 4000 psi = 10 × gpm at 40 psi)

        return lines.nozzle(f"{kind}:{int(parts[0])}", float(parts[1]))
    if kind == "measured" and len(parts) == 3:
        return from_measurement(float(parts[0]), float(parts[1]), float(parts[2]))
    raise ValueError(f"Cannot parse nozzle spec {spec!r}")


# ---- jet physics ----------------------------------------------------------


def jet_velocity(pressure_bar: float, velocity_coefficient: float = 0.95) -> float:
    """Exit velocity in m/s: v = Cv · √(2ΔP/ρ) (Bernoulli)."""
    return velocity_coefficient * math.sqrt(2.0 * bar_to_pa(pressure_bar) / WATER_DENSITY)


def impact_force(flow_lpm: float, pressure_bar: float, velocity_coefficient: float = 0.95) -> float:
    """Total jet impact force in newtons on a surface normal to the jet: F = ρ·Q·v.

    This is the force at the nozzle exit. Real impact drops with distance as
    the jet breaks up and drags air, so use it to compare designs at similar
    distances, not as an absolute value far from the nozzle.
    """
    return WATER_DENSITY * lpm_to_m3s(flow_lpm) * jet_velocity(pressure_bar, velocity_coefficient)

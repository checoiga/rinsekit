"""Flat-spray nozzle lines the rinse designer can choose from.

A family is written as the spray angle for quick-connect pressure-washer tips
("25"), "vj:25" for Spraying Systems VeeJet, "meg:15" for WashJet MEG, and
"turbo:20" for rotary nozzles.

All sizes are given in one unit, the pressure-washer "size": US gal/min at
4000 psi, which equals 10 × the US gal/min at 40 psi used as the capacity size
by Spraying Systems. So size 3.0 is the same flow as tip 25030, VeeJet 2503
and MEG 2503. Every flat fan follows Q ∝ √P (flow exponent 0.5, Spraying
Systems Cat. 75 technical reference).

Data from Spraying Systems Co. Catalog 75 (VeeJet H-VV/H-U and WashJet MEG
pages): spray angles, capacity sizes and pressure ranges. Not every angle is
made in every size: check the catalog before ordering.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..units import gpm_to_lpm, psi_to_bar
from . import nozzles

PSI40_BAR = psi_to_bar(40.0)
TIP_COLOURS = {0: "red", 15: "yellow", 25: "green", 40: "white", 65: "black"}


@dataclass(frozen=True)
class Line:
    key: str
    name: str
    angles: tuple[int, ...]
    sizes: tuple[float, ...]  # pressure-washer size units (gpm at 4000 psi = 10 × gpm at 40 psi)
    p_min_bar: float
    p_max_bar: float


LINES = {
    "qc": Line("qc", "quick-connect pressure-washer tips", (15, 25, 40, 65),
               (1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0, 6.5, 7.0, 8.0, 9.0, 10.0, 12.0, 15.0),
               3.0, psi_to_bar(5000.0)),
    "vj": Line("vj", "VeeJet H-VV / H-U (Spraying Systems)", (15, 25, 40, 50, 65, 80, 110),
               (1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 15.0, 20.0, 25.0, 30.0, 40.0, 50.0,
                60.0, 80.0, 100.0, 150.0, 200.0),
               psi_to_bar(20.0), psi_to_bar(500.0)),
    "meg": Line("meg", "WashJet MEG (Spraying Systems)", (5, 15, 25, 40, 50, 65),
                (1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0, 6.5, 7.0, 7.5, 8.0, 9.0, 10.0, 11.0,
                 12.0, 13.0, 14.0, 15.0, 16.0, 18.0, 20.0, 25.0, 30.0, 35.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0),
                psi_to_bar(300.0), psi_to_bar(4000.0)),
}


def split(family: str) -> tuple[str, int]:
    """(line key, spray angle) of a family string."""
    if family.startswith("turbo"):
        return "turbo", int(float(family.split(":")[1]))
    if ":" in family:
        key, ang = family.split(":")
        return key, int(ang)
    return "qc", int(family)


def family(line: str, angle: int) -> str:
    return str(angle) if line == "qc" else f"{line}:{angle}"


def _capacity_code(size: float) -> str:
    """Spraying Systems capacity size from a pressure-washer size: 0.6 gpm at 40 psi → "06"."""
    if size < 10:
        txt = f"{size:g}".replace(".", "")
        return "0" + txt
    return f"{size:g}"


def nozzle(fam: str, size: float) -> nozzles.Nozzle:
    line, angle = split(fam)
    if line == "turbo":
        return nozzles.rotary(f"{round(size * 10):03d}", float(angle))
    if line == "qc":
        return nozzles.pressure_washer(f"{angle:02d}{round(size * 10):03d}")
    ln = LINES[line]
    return nozzles.Nozzle(name=code(fam, size), flow_ref_lpm=gpm_to_lpm(size / 10.0),
                          pressure_ref_bar=PSI40_BAR, spray_angle_deg=float(angle),
                          pattern="solid_stream" if angle == 0 else "flat_fan", max_pressure_bar=ln.p_max_bar)


def code(fam: str, size: float) -> str:
    """Ordering code."""
    line, angle = split(fam)
    if line == "turbo":
        return f"turbo {round(size * 10):03d}"
    if line == "qc":
        return f"{angle:02d}{round(size * 10):03d}"
    cap = _capacity_code(size)
    if line == "vj":
        return f"1/4 {'H-VV' if size < 10 else 'H-U'} {angle:02d}{cap}"
    return f"1/4 MEG {angle:02d}{cap}"


def spec(fam: str, size: float) -> str:
    """Nozzle as written in a station file."""
    line, angle = split(fam)
    if line == "turbo":
        return f"turbo:{round(size * 10):03d}:{angle}"
    if line == "qc":
        return f"hp:{code(fam, size)}"
    return f"{line}:{angle}:{size:g}"


def name(fam: str) -> str:
    """Plural family name for tables."""
    line, angle = split(fam)
    if line == "turbo":
        return f"rotary {angle}° nozzles"
    if line == "qc":
        colour = TIP_COLOURS.get(angle)
        return f"{angle}° flat fans" + (f" ({colour} tip)" if colour else "")
    return f"{angle}° {'VeeJet' if line == 'vj' else 'WashJet MEG'}"


def words(fam: str) -> str:
    """Singular description."""
    line, angle = split(fam)
    if line == "turbo":
        return f"rotary {angle}° nozzle"
    if line == "qc":
        colour = TIP_COLOURS.get(angle)
        return f"{angle}° flat fan" + (f", {colour} quick-connect tip" if colour else "")
    return f"{angle}° {LINES[line].name}"


def full_name(fam: str, size: float) -> str:
    """Name to search or order the nozzle by: maker and line, code, angle, size."""
    line, angle = split(fam)
    c = code(fam, size)
    if line == "turbo":
        return f"Rotary (turbo) nozzle {round(size * 10):03d}, {angle}° cone, pressure-washer size {size:g}"
    if line == "qc":
        colour = TIP_COLOURS.get(angle)
        return (f"Quick-connect pressure-washer tip {c} – {angle}°" + (f" {colour}" if colour else "")
                + f", size {size:g} (1/4\" quick-connect plug)")
    if line == "vj":
        return (f"Spraying Systems VeeJet {c} – {angle}° flat fan, capacity {_capacity_code(size)} "
                f"({size / 10:g} gpm at 40 psi), 1/4\" male NPT")
    return (f"Spraying Systems WashJet {c} – {angle}° flat fan, capacity {_capacity_code(size)} "
            f"({size / 10:g} gpm at 40 psi), 1/4\" male NPT")


def pressure_range(fam: str) -> tuple[float, float]:
    line, _ = split(fam)
    if line == "turbo":
        return 10.0, psi_to_bar(4000.0)
    ln = LINES[line]
    return ln.p_min_bar, ln.p_max_bar


def sizes(fam: str) -> tuple[float, ...]:
    line, _ = split(fam)
    return LINES["qc"].sizes if line == "turbo" else LINES[line].sizes

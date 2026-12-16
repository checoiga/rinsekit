"""Pick the kind of pump for a duty point: multistage centrifugal (Altamira TX)
or positive displacement (Comet plunger, piston or membrane).

pump_type = "auto" lets rinsekit decide; "multistage" or "piston" forces one,
and the other kind is still shown as the alternative.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import altamira_tx, comet

PUMP_TYPES = ("auto", "multistage", "piston")
PARALLEL_PENALTY = 0.15  # each extra pump in parallel counts as 15 % more power (cost, space, upkeep)


@dataclass
class Choice:
    pump_type: str            # "multistage" or "piston", the one to buy
    asked: str                # what the user asked: auto, multistage or piston
    reason: str
    multistage: altamira_tx.Candidate | None
    piston: comet.Candidate | None

    @property
    def chosen(self):
        return self.multistage if self.pump_type == "multistage" else self.piston

    def label(self, kind: str | None = None) -> str:
        kind = kind or self.pump_type
        if kind == "multistage":
            c = self.multistage
            return f"Altamira {c.model.code} · {c.model.hp:g} HP" if c else "no multistage model fits"
        c = self.piston
        if not c:
            return "no piston/plunger model fits"
        many = f"{c.count} × " if c.count > 1 else ""
        return f"{many}Comet {c.model.model} ({c.model.kind}) · {c.rpm:.0f} rpm · {c.total_kw / comet.HP_TO_KW:.1f} HP"


def _score_ms(c: altamira_tx.Candidate) -> float:
    return c.shaft_kw * (1.0 if c.motor_ok else 1.3)


def _score_pd(c: comet.Candidate) -> float:
    return c.total_kw * (1 + PARALLEL_PENALTY * (c.count - 1))


def choose(flow_lpm: float, pressure_bar: float, pump_type: str = "auto") -> Choice:
    if pump_type not in PUMP_TYPES:
        raise ValueError(f"pump_type must be one of {PUMP_TYPES}")
    ms = next(iter(altamira_tx.select(flow_lpm, pressure_bar, count=1)), None)
    pd = next(iter(comet.select(flow_lpm, pressure_bar, count=1)), None)
    if pump_type != "auto":
        got = ms if pump_type == "multistage" else pd
        reason = "chosen by hand" + ("" if got else ": no catalog model fits this duty, ask the supplier")
        return Choice(pump_type, pump_type, reason, ms, pd)
    if ms and not pd:
        return Choice("multistage", "auto", "only a multistage pump fits", ms, pd)
    if pd and not ms:
        return Choice("piston", "auto",
                      f"{pressure_bar:.0f} bar is above what the multistage pumps reach" if pressure_bar > 20
                      else "no multistage model fits this flow", ms, pd)
    if not ms and not pd:
        return Choice("piston" if pressure_bar > 20 else "multistage", "auto",
                      "no catalog model fits: ask the supplier for this duty", None, None)
    a, b = _score_ms(ms), _score_pd(pd)
    if a <= b:
        return Choice("multistage", "auto",
                      f"less power ({ms.shaft_kw:.1f} vs {pd.total_kw:.1f} kW), one pump, simpler to run", ms, pd)
    return Choice("piston", "auto",
                  f"less power ({pd.total_kw:.1f} vs {ms.shaft_kw:.1f} kW)"
                  + (f", {pd.count} pumps in parallel" if pd.count > 1 else ""), ms, pd)


def render(flow_lpm: float, pressure_bar: float, pump_type: str = "auto") -> list[str]:
    c = choose(flow_lpm, pressure_bar, pump_type)
    other = "piston" if c.pump_type == "multistage" else "multistage"
    names = {"multistage": "multistage centrifugal", "piston": "positive displacement (piston/plunger/membrane)"}
    return ["## Pump type",
            f"- Asked: {c.asked}. Chosen: **{names[c.pump_type]}** – {c.label()} ({c.reason}).",
            f"- Other option: {names[other]} – {c.label(other)}.",
            "- Change it with `pump_type` (auto, multistage, piston); both catalogs are listed below.", ""]

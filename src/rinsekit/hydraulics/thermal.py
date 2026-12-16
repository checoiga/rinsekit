"""Heating for hot-water washing. Grease and emulsified degreaser rinse off far
better at 50–60 °C, but heating a once-through flow is expensive, which is
why wash stations recirculate from a heated tank."""

from __future__ import annotations

from rinsekit.units import WATER_CP, WATER_DENSITY


def heating_power_kw(flow_lpm: float, delta_t_c: float) -> float:
    """Power to heat a continuous flow by delta_t_c: P = ṁ · cp · ΔT."""
    mass_flow = flow_lpm / 60.0 * WATER_DENSITY / 1000.0  # kg/s
    return mass_flow * WATER_CP * delta_t_c


def tank_heatup_hours(volume_l: float, delta_t_c: float, heater_kw: float, losses_kw: float = 0.0) -> float:
    """Hours to bring a tank up to temperature."""
    net = heater_kw - losses_kw
    if net <= 0:
        raise ValueError("Heater power does not exceed losses")
    energy_kj = volume_l * WATER_DENSITY / 1000.0 * WATER_CP * delta_t_c
    return energy_kj / net / 3600.0


def recirculated_heating_kw(
    flow_lpm: float, makeup_fraction: float, delta_t_c: float, losses_kw: float = 0.0
) -> float:
    """Steady heating with recirculation: only the make-up water (fresh water
    replacing drag-out, evaporation and purge) has to be heated from cold."""
    if not 0 <= makeup_fraction <= 1:
        raise ValueError("Make-up fraction must be in [0, 1]")
    return heating_power_kw(flow_lpm * makeup_fraction, delta_t_c) + losses_kw

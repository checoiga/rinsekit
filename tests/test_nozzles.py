import math

import pytest

from rinsekit.spray import nozzles


def test_flow_follows_square_root_of_pressure():
    n = nozzles.iso_agricultural("04")
    assert n.flow(3.0) == pytest.approx(1.58)
    assert n.flow(12.0) == pytest.approx(1.58 * 2)  # 4× pressure → 2× flow


def test_pressure_for_flow_is_inverse_of_flow():
    n = nozzles.pressure_washer("25030")
    assert n.pressure_for_flow(n.flow(87.0)) == pytest.approx(87.0)


def test_pressure_washer_code_reference_point():
    # Size 3.0 = 3.0 US gal/min at 4000 psi
    n = nozzles.pressure_washer("25030")
    assert n.spray_angle_deg == 25
    assert n.flow(nozzles.PRESSURE_WASHER_REF_BAR) == pytest.approx(3.0 * 3.78541)


def test_zero_degree_code_is_solid_stream():
    assert nozzles.pressure_washer("00040").pattern == "solid_stream"


def test_size_for_pressure_round_trips():
    size = nozzles.pressure_washer_size_for(flow_lpm=2.35, pressure_bar=106.6)
    n = nozzles.pressure_washer(f"25{round(size * 10):03d}")
    assert n.flow(106.6) == pytest.approx(2.35, rel=0.05)


def test_parse_specs():
    assert nozzles.parse("hp:40015").spray_angle_deg == 40
    assert nozzles.parse("iso:03:80").spray_angle_deg == 80
    measured = nozzles.parse("measured:3.1:5:65")
    assert measured.flow(5) == pytest.approx(3.1)
    with pytest.raises(ValueError):
        nozzles.parse("foo:1")


def test_orifice_matches_bernoulli():
    # 1 mm orifice, Cd = 1, 1 bar: Q = A·√(2Δp/ρ)
    n = nozzles.from_orifice(1.0, 40, discharge_coefficient=1.0)
    expected = math.pi * 0.001**2 / 4 * math.sqrt(2e5 / 998.0) * 60_000
    assert n.flow(1.0) == pytest.approx(expected)


def test_jet_velocity_and_impact_by_hand():
    # 100 bar, Cv = 1: v = √(2·1e7/998) = 141.6 m/s
    v = nozzles.jet_velocity(100, velocity_coefficient=1.0)
    assert v == pytest.approx(141.56, rel=1e-3)
    # 6 L/min at that velocity: F = ρ·Q·v = 998 · 1e-4 · 141.56 = 14.1 N
    assert nozzles.impact_force(6.0, 100, velocity_coefficient=1.0) == pytest.approx(14.13, rel=1e-3)


def test_impact_scales_with_pressure_for_a_given_nozzle():
    n = nozzles.pressure_washer("25030")
    f_low = nozzles.impact_force(n.flow(5), 5)
    f_high = nozzles.impact_force(n.flow(125), 125)
    # Q ∝ √P and v ∝ √P, so F ∝ P
    assert f_high / f_low == pytest.approx(25.0)

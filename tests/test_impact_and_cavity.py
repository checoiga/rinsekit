import math

import pytest

from rinsekit.spray import cavity, impact, nozzles


# ---- rotary nozzles and impact -------------------------------------------------


def test_turbo_spec_parses_as_rotary():
    n = nozzles.parse("turbo:030:25")
    assert n.pattern == "rotary"
    assert n.spray_angle_deg == 25
    # same size convention as pressure-washer nozzles
    assert n.flow(nozzles.PRESSURE_WASHER_REF_BAR) == pytest.approx(3.0 * 3.78541)


def test_unknown_pattern_is_rejected():
    with pytest.raises(ValueError):
        nozzles.Nozzle("x", 1.0, 1.0, 20, pattern="spiral")


def test_exit_area_matches_flow_over_velocity():
    n = nozzles.pressure_washer("00030")
    a0 = impact.exit_area_m2(n, 100)
    assert a0 * nozzles.jet_velocity(100) == pytest.approx(n.flow(100) / 60_000)


def test_flat_fan_impact_falls_with_distance_squared():
    n = nozzles.pressure_washer("25030")
    near = impact.peak_impact_bar(n, 100, 0.2, attenuation_m=0)
    far = impact.peak_impact_bar(n, 100, 0.4, attenuation_m=0)
    assert near / far == pytest.approx(4.0, rel=1e-6)  # geometry alone
    # with the loss in air the far jet is weaker still
    assert impact.peak_impact_bar(n, 100, 0.2) / impact.peak_impact_bar(n, 100, 0.4) > 4.0


def test_rotary_peak_beats_fan_at_same_flow_and_pressure():
    fan = nozzles.pressure_washer("25030")
    turbo = nozzles.rotary("030", 25)
    assert impact.peak_impact_bar(turbo, 100, 0.25) > 3 * impact.peak_impact_bar(fan, 100, 0.25)


def test_rotary_mean_is_far_below_peak():
    turbo = nozzles.rotary("030", 20)
    peak = impact.peak_impact_bar(turbo, 100, 0.25)
    mean = impact.mean_impact_bar(turbo, 100, 0.25)
    assert mean < peak / 10


def test_fan_mean_equals_peak():
    fan = nozzles.pressure_washer("40015")
    assert impact.mean_impact_bar(fan, 80, 0.3) == pytest.approx(impact.peak_impact_bar(fan, 80, 0.3))


def test_solid_jet_at_zero_distance_carries_full_momentum_flux():
    # F / A0 = ρ·Q·v / (Q/v) = ρ·v²
    n = nozzles.pressure_washer("00030")
    v = nozzles.jet_velocity(100)
    expected_bar = 998.0 * v * v / 1e5
    assert impact.peak_impact_bar(n, 100, 0.0) == pytest.approx(expected_bar, rel=1e-6)


# ---- cavity coverage -----------------------------------------------------------


CUP = cavity.Cavity(width_m=0.30, depth_m=0.25)


def test_straight_jet_reaches_only_the_bottom():
    res = cavity.analyse(CUP, [cavity.Spray(0, 0, 0.2)])
    assert res["bottom"].coverage == 1.0
    assert res["upstream wall"].coverage == 0.0
    assert res["downstream wall"].coverage == 0.0


def test_tilt_reaches_the_wall_it_faces_and_shadows_the_bottom():
    res = cavity.analyse(CUP, [cavity.Spray(30, 0, 0.2)])
    assert res["downstream wall"].coverage == 1.0  # tan 30° · 0.25 = 0.144 < 0.30
    assert res["upstream wall"].coverage == 0.0
    # bottom shadow near the upstream wall: h·tan β = 0.144 of 0.30
    shadow = CUP.depth_m * math.tan(math.radians(30)) / CUP.width_m
    assert res["bottom"].coverage == pytest.approx(1 - shadow, abs=0.02)


def test_steep_tilt_cannot_reach_the_bottom_corner():
    # tan 70° = 2.75: reaches at most 0.30 / 2.75 = 0.109 m down the wall
    res = cavity.analyse(CUP, [cavity.Spray(70, 0, 0.2)])
    assert res["downstream wall"].coverage == pytest.approx(0.109 / 0.25, abs=0.02)


def test_max_full_wall_tilt():
    assert CUP.max_tilt_full_wall_deg == pytest.approx(math.degrees(math.atan(0.30 / 0.25)))
    lo, hi = cavity.suggest_tilts(CUP)
    assert lo == -hi and 0 < hi < CUP.max_tilt_full_wall_deg


def test_grazing_rays_do_not_count():
    # A 3° sheet around 0° grazes the walls at 88.5°: not a useful hit.
    res = cavity.analyse(CUP, [cavity.Spray(0, 3, 0.2)])
    assert res["upstream wall"].coverage == 0.0
    loose = cavity.analyse(CUP, [cavity.Spray(0, 3, 0.2)], max_incidence_deg=90)
    assert loose["upstream wall"].coverage == 1.0


def test_paths_and_incidence_by_hand():
    res = cavity.analyse(CUP, [cavity.Spray(30, 0, 0.2)])
    bottom = res["bottom"]
    assert bottom.worst_path_m == pytest.approx((0.2 + 0.25) / math.cos(math.radians(30)))
    assert bottom.mean_incidence_deg == pytest.approx(30)
    assert res["downstream wall"].mean_incidence_deg == pytest.approx(60)


def test_shortest_path_wins_between_sprays():
    near = cavity.Spray(0, 0, 0.10)
    far = cavity.Spray(0, 0, 0.30)
    res = cavity.analyse(CUP, [far, near])
    assert res["bottom"].worst_path_m == pytest.approx(0.35)
    assert res["bottom"].worst_point.spray_index == 1


def test_invalid_inputs():
    with pytest.raises(ValueError):
        cavity.Cavity(0, 0.2)
    with pytest.raises(ValueError):
        cavity.analyse(CUP, [])
    with pytest.raises(ValueError):
        cavity.analyse(CUP, [cavity.Spray(85, 20, 0.2)])


def test_air_loss_and_calibration():
    n = nozzles.pressure_washer("25030")
    geo = impact.peak_impact_bar(n, 100, 1.0, attenuation_m=0)
    assert impact.peak_impact_bar(n, 100, 1.0, attenuation_m=2.0) == pytest.approx(geo * math.exp(-0.5))
    # two tests that agree at lambda = 4 m are calibrated back to 4 m
    lance = nozzles.from_measurement(14, 110, 0)
    fan = nozzles.pressure_washer("65080")
    target = impact.peak_impact_bar(lance, 110, 2.5, attenuation_m=4.0)
    lo, hi = 0.05, 2.5
    for _ in range(80):
        mid = (lo + hi) / 2
        if impact.peak_impact_bar(fan, 10, mid, attenuation_m=4.0) > target:
            lo = mid
        else:
            hi = mid
    lam = impact.calibrate_attenuation((lance, 110, 2.5), (fan, 10, lo))
    assert lam == pytest.approx(4.0, rel=1e-3)


def test_zero_degree_tip_opens_and_is_a_solid_stream():
    lance = nozzles.from_measurement(14, 110, 0)
    assert lance.pattern == "solid_stream"
    a1 = impact.struck_area_m2(lance, 110, 1.0)
    a2 = impact.struck_area_m2(lance, 110, 2.0)
    assert a2 > 3 * a1  # the cone opens: area grows ~ with distance squared

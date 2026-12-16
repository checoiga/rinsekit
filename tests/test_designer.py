import math

import pytest

from rinsekit.spray import designer, nozzles, station

EXAMPLE = "examples/rinse_design/tray_with_pocket.toml"


def _brief(**kw):
    base = dict(
        height_m=1.0,
        conveyor_speed_m_min=1.5,
        distance_min_m=0.15,
        distance_max_m=0.45,
        manual=station.ManualReference(110, 5.7, 60, 1.2, 25, 2.0),
    )
    base.update(kw)
    return designer.Brief(**base)


def test_example_meets_every_rule():
    d = designer.design(designer.load(EXAMPLE))
    o = d.best
    assert o is not None and o.passes
    b = d.brief
    # Dose per face from first principles: nozzles on a face × flow / area rate.
    face = o.result.bars[0].bar.face
    per_face = sum(br.layout.nozzle_count for br in o.result.bars if br.bar.face == face)
    q = o.result.bars[0].flow_per_nozzle_lpm
    assert o.dose == pytest.approx(per_face * q / (b.conveyor_speed_m_min * b.height_m), rel=1e-6)
    assert o.dose >= b.target_dose
    assert o.impact_far_bar >= b.target_impact
    assert o.result.point.pump_pressure_bar * (1 + b.margin) <= b.max_pump_bar
    # Every cavity surface reached in the full check.
    st = designer._station(b, o.result.bars[0].bar.nozzle, o.pressure_bar, o.cavity_tilt_deg,
                           b.distance_min_m, d.supply, True, o.oscillating)
    assert all(c.coverage >= 0.95 for c in station.evaluate(st).cavity)


def test_chosen_is_cheapest_passing_option():
    d = designer.design(designer.load(EXAMPLE))
    passing = [o for o in d.options if o.passes]
    assert d.best is designer._pick(passing)


def test_fixed_spacing_set_at_nearest_distance():
    d = designer.design(_brief(oscillation_stroke_m=0, rotary=False, fan_angles=[40], nozzle_line="qc"))
    bar = next(b for b in d.best.result.bars if b.bar.tilt_deg == 0)
    width = 2 * 0.15 * math.tan(math.radians(20))
    assert bar.layout.footprint_width_m == pytest.approx(width)
    assert bar.layout.overlap_fraction >= 0.3 - 1e-9


def test_no_cavity_gives_two_bars_per_side():
    d = designer.design(_brief(sides=1))
    assert len(d.best.result.bars) == 2


def test_oscillation_rule_blocks_fast_strokes():
    d = designer.design(_brief(rotary=False, fan_angles=[15], max_strokes_per_min=5, bar_mode="auto"))
    osc = [o for o in d.options if o.oscillating]
    assert osc and not osc[0].passes
    assert any("strokes/min" in r for r in osc[0].reasons)


def test_higher_dose_factor_needs_more_water():
    a = designer.design(_brief(sides=1, dose_factor=1.0, nozzle_line="qc"))
    b = designer.design(_brief(sides=1, dose_factor=10.0, nozzle_line="qc"))
    assert b.best.result.point.flow_lpm > a.best.result.point.flow_lpm
    assert b.best.dose >= 10 * a.brief.manual.dose_l_per_m2


def test_station_file_round_trip():
    d = designer.design(designer.load(EXAMPLE))
    import tomllib

    st = station.from_dict(tomllib.loads(designer.station_toml(d)))
    r = station.evaluate(st)
    assert r.point.flow_lpm == pytest.approx(d.best.result.point.flow_lpm, rel=0.01)


def test_bad_brief_is_rejected():
    with pytest.raises(ValueError):
        _brief(distance_min_m=0.0)


def test_conventional_tips_only():
    d = designer.design(_brief(nozzle_types="flat", nozzle_line="qc"))
    assert d.best is not None
    assert not d.best.family.startswith("turbo")
    assert all(not o.family.startswith("turbo") for o in d.options)
    assert "quick-connect tip" in designer.render(d)


def test_conventional_alternative_is_listed_when_rotary_wins():
    d = designer.design(designer.load(EXAMPLE))
    conv = designer.best_conventional(d)
    if d.best.family.startswith("turbo"):
        assert conv is not None and conv.passes
        assert "With conventional flat-fan tips" in designer.render(d)


def test_least_water_uses_less_water_than_least_power():
    w = designer.design(_brief(nozzle_types="flat", optimise="water"))
    p = designer.design(_brief(nozzle_types="flat", optimise="power"))
    assert w.best.result.point.flow_lpm <= p.best.result.point.flow_lpm + 1e-9
    assert p.best.result.hydraulic_kw <= w.best.result.hydraulic_kw * 1.3 + 1e-9


def test_tip_colours_in_names():
    assert "green" in designer._family_name("25")
    assert "black" in designer._family_name("65")


def test_nozzle_menu_forces_type_size_and_bars():
    d = designer.design(_brief(sides=1, nozzle_types="40", size=3.0, bar_mode="fixed"))
    assert d.best.family == "40" and d.best.size == 3.0 and not d.best.oscillating
    assert d.recommended is not None  # rinsekit's own pick is kept for comparison
    text = designer.render(d)
    assert "rinsekit's recommendation" in text and "Other sizes of this nozzle" in text


def test_free_choice_has_no_separate_recommendation():
    d = designer.design(_brief(sides=1))
    assert d.recommended is None


def test_menu_values_from_dict():
    import tomllib

    cfg = tomllib.load(open(EXAMPLE, "rb"))
    cfg["rules"].update(nozzle_types="25", size="auto", bar_mode="oscillating")
    cfg["bars"]["max_bars"] = 2
    b = designer.from_dict(cfg)
    assert (b.nozzle_types, b.size, b.bar_mode, b.max_bars) == ("25", None, "oscillating", 2)


def test_rotary_off_by_default():
    d = designer.design(_brief(sides=1))
    assert all(not o.family.startswith("turbo") for o in d.options)
    d = designer.design(_brief(sides=1, rotary=True))
    assert any(o.family.startswith("turbo") for o in d.options)


def test_fixed_bars_and_bar_limit_by_default():
    d = designer.design(designer.load(EXAMPLE))
    assert len(d.best.result.bars) <= 4
    assert not any(b.bar.oscillating for b in d.best.result.bars)


def test_bar_limit_is_respected():
    for n in (2, 4, 6):
        d = designer.design(_brief(sides=2, max_bars=n, cavity=designer.cav_mod.Cavity(0.3, 0.25)))
        assert all(len(o.result.bars) <= n for o in d.options)


def test_narrow_fans_fail_pocket_with_two_bars_per_side():
    import dataclasses

    d = designer.design(dataclasses.replace(designer.load(EXAMPLE), sides=2, nozzle_line="qc"))
    yellow = next(o for o in d.options if o.family == "15")
    assert any("pocket not fully reached" in r for r in yellow.reasons)


def test_diagram_is_an_svg_with_every_bar():
    d = designer.design(designer.load(EXAMPLE))
    svg = designer.diagram_svg(d)
    assert svg.startswith("<svg") and svg.rstrip().endswith("</svg>")
    assert svg.count('r="8"') == len(designer.physical_pipes(d))  # one circle per pipe in the top view
    assert "PUMP" in svg


def test_spraying_systems_lines_are_offered():
    d = designer.design(designer.load(EXAMPLE))
    lines_seen = {designer.nozzle_lines.split(o.family)[0] for o in d.options}
    assert {"qc", "vj", "meg"} <= lines_seen
    for o in d.options:
        lo, hi = designer.nozzle_lines.pressure_range(o.family)
        assert lo - 1e-9 <= o.pressure_bar <= hi + 1e-9
        assert o.pressure_bar >= d.brief.min_nozzle_pressure_bar


def test_veejet_and_meg_codes_follow_the_catalog():
    L = designer.nozzle_lines
    assert L.code("vj:25", 6) == "1/4 H-VV 2506"     # 0.6 gpm at 40 psi
    assert L.code("vj:65", 10) == "1/4 H-U 6510"     # 1.0 gpm at 40 psi
    assert L.code("meg:15", 4) == "1/4 MEG 1504"
    # MEG 04 gives 2.0 gpm at 1000 psi in the catalog table
    assert L.nozzle("meg:15", 4).flow(68.95) / 3.78541 == pytest.approx(2.0, rel=0.02)


def test_two_pipes_carry_all_nozzles_with_mixed_angles():
    d = designer.design(designer.load(EXAMPLE))
    pipes = designer.physical_pipes(d)
    assert len(pipes) == 2
    assert sum(len(p.nozzles) for p in pipes) == d.best.nozzle_count
    for p in pipes:
        assert len({a for a, _ in p.nozzles}) >= 2 or len({c for _, c in p.nozzles}) >= 2
        assert p.pipe.flow_variation <= 0.05
    assert designer.pipe_gaps(d, pipes) == []
    assert "Pipes to build" in designer.render(d)


def test_farthest_surface_is_the_pocket_bottom():
    b = designer.load(EXAMPLE)
    assert b.distance_max_m == pytest.approx(b.distance_min_m + b.cavity.depth_m)


def test_no_water_wasted_off_the_part():
    d = designer.design(designer.load(EXAMPLE))
    assert designer.overspray(d.best.result.bars, d.brief.height_m) <= d.brief.max_overspray
    # every fan of every pipe lands on the part
    for p in designer.physical_pipes(d):
        for (tilt, cross), h in zip(p.nozzles, p.positions_m):
            w = designer._footprint(d, tilt) / math.cos(math.radians(cross))
            centre = h + d.brief.distance_min_m * math.tan(math.radians(cross))
            assert centre - w / 2 >= -0.01 and centre + w / 2 <= d.brief.height_m + 0.01
    # a fan wider than the part fails the rule
    wide = [o for o in d.options if "110" in o.family]
    assert wide and not wide[0].passes


def test_fewest_nozzles_among_near_best():
    d = designer.design(designer.load(EXAMPLE))
    best_kw = min(o.result.hydraulic_kw for o in d.options if o.passes)
    near = [o for o in d.options if o.passes and o.result.hydraulic_kw <= best_kw * 1.2]
    assert d.best.nozzle_count == min(o.nozzle_count for o in near)


def test_field_test_sets_the_target_and_second_test_calibrates_air_loss():
    import dataclasses

    b = designer.load(EXAMPLE)
    lo, hi = b.manual.threshold_impact_bar
    assert lo < hi  # it cleaned at 2.5 m and not at 3 m
    near = designer.design(dataclasses.replace(b, calibration_test=dict(
        spray_angle_deg=65, flow_lpm=14, pressure_bar=17, cleans_at_m=0.6)))
    far = designer.design(dataclasses.replace(b, calibration_test=dict(
        spray_angle_deg=65, flow_lpm=14, pressure_bar=17, cleans_at_m=0.3)))
    assert near.brief.calibrated_from_test and "calibrated" in near.notes[0]
    # a fan that cleans from farther away means a weaker threshold: a smaller pump
    assert near.best.result.point.flow_lpm < far.best.result.point.flow_lpm
    with designer.impact.attenuation(near.brief.air_attenuation_m):
        lance = b.manual.peak_impact_bar
        fan = designer.impact.peak_impact_bar(designer.nozzles.from_measurement(14, 17, 65), 17, 0.6)
    assert fan == pytest.approx(lance, rel=0.02)  # λ is rounded to 1 cm


def test_impact_safety_margin_raises_the_force_target():
    import tomllib
    from rinsekit.spray import designer as dz
    cfg = tomllib.load(open("examples/rinse_design/tray_with_pocket.toml", "rb"))
    base = dz.from_dict(cfg)
    cfg["rules"]["impact_safety_pct"] = 15
    safe = dz.from_dict(cfg)
    assert safe.target_impact == pytest.approx(base.target_impact * 1.15)
    d = dz.design(safe)
    assert d.best.impact_far_bar >= safe.target_impact * 0.999
    assert d.best.impact_far_bar >= base.target_impact * 1.149  # the stronger target is met
    assert "15 % safety margin" in dz.render(d)


def test_impact_max_margin_caps_the_force():
    import tomllib
    from rinsekit.spray import designer as dz
    cfg = tomllib.load(open("examples/rinse_design/tray_with_pocket.toml", "rb"))
    cfg["rules"]["impact_safety_pct"] = 15
    free = dz.design(dz.from_dict(cfg))
    cfg["rules"]["impact_max_pct"] = 40
    capped_brief = dz.from_dict(cfg)
    capped = dz.design(capped_brief)
    lance = capped_brief.manual.peak_impact_bar
    got = capped.best.impact_far_bar / lance - 1
    if not capped.notes or "No tip size lands" not in capped.notes[0]:
        assert 0.15 - 1e-6 <= got <= 0.40 + 1e-6
    assert free.best.impact_far_bar / lance - 1 > 0.40 or got <= 0.40 + 1e-6
    with pytest.raises(ValueError):
        cfg["rules"]["impact_max_pct"] = 10
        dz.from_dict(cfg)


def test_conveyor_speed_suggested_from_hand_rinse_time():
    import tomllib
    from rinsekit.spray import designer as dz
    cfg = tomllib.load(open("examples/rinse_design/tray_with_pocket.toml", "rb"))
    b = dz.from_dict(cfg)
    assert b.conveyor_speed_auto
    # width 1.0 m along travel; 40 s × 1.25 = 50 s → 1.2 m/min
    assert b.conveyor_speed_m_min == pytest.approx(1.0 * 60 / 50, abs=0.01)
    assert b.line_rinse_time_s >= 49.9
    cfg["part"]["rinse_time_margin_pct"] = 0
    assert dz.from_dict(cfg).conveyor_speed_m_min == pytest.approx(1.5)
    cfg["part"]["conveyor_speed_m_min"] = 1.6
    fast = dz.from_dict(cfg)
    assert not fast.conveyor_speed_auto
    cfg["part"]["rinse_time_margin_pct"] = 25
    assert "slow the conveyor down" in dz._speed_line(dz.from_dict(cfg))


def test_nozzles_matched_to_the_smallest_multistage_pump():
    import tomllib
    from rinsekit.spray import designer as dz, lines as nl
    cfg = tomllib.load(open("examples/rinse_design/tray_with_pocket.toml", "rb"))
    cfg["rules"]["impact_safety_pct"] = 10
    cfg["rules"]["impact_max_pct"] = 15
    cfg["pump"]["pump_type"] = "multistage"
    d = dz.design(dz.from_dict(cfg))
    m = dz.match_to_pump(d)
    assert m is not None
    lo, hi = nl.pressure_range(m.design.best.family)
    assert max(lo, 10) <= m.nozzle_bar <= hi
    assert 9.9 <= m.force_pct <= 15.1
    assert 0.5 < m.bep_ratio < 1.5
    assert m.design.notes[0].startswith("Nozzles matched to the pump")

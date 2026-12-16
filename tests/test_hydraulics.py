import pytest

from rinsekit.hydraulics import power, pumps, thermal
from rinsekit.spray import nozzles
from rinsekit.hydraulics.pipes import Pipe, friction_factor, water_viscosity


def test_water_viscosity_at_20c():
    assert water_viscosity(20) == pytest.approx(1.002e-3, rel=0.01)


def test_friction_factor_laminar_and_turbulent():
    assert friction_factor(1000, 0) == pytest.approx(0.064)
    # Smooth pipe, Re = 1e5: Moody chart ≈ 0.018
    assert friction_factor(1e5, 0) == pytest.approx(0.018, rel=0.03)


def test_pipe_loss_grows_about_with_flow_squared():
    pipe = Pipe(length_m=10, diameter_mm=20, material="pvc")
    ratio = pipe.loss_bar(40) / pipe.loss_bar(20)
    assert 3.3 < ratio < 4.0  # turbulent: slightly below 4 because f drops with Re


def test_pump_curve_interpolation_and_validation():
    curve = pumps.PumpCurve("p", [(0, 7.0), (50, 0.0)])
    assert curve.pressure(25) == pytest.approx(3.5)
    with pytest.raises(ValueError):
        pumps.PumpCurve("bad", [(0, 1.0), (10, 2.0)])


def test_curve_from_head():
    curve = pumps.PumpCurve.from_head("p", [(0, 70), (50, 0)])
    assert curve.pressure(0) == pytest.approx(6.86, rel=1e-2)


def test_operating_point_balances_pump_and_nozzles():
    curve = pumps.PumpCurve("p", [(0, 7.0), (50, 0.0)])
    nz = [nozzles.iso_agricultural("04")] * 3
    op = pumps.operating_point(curve, nz)
    assert curve.pressure(op.flow_lpm) == pytest.approx(
        pumps.nozzle_system_pressure(nz, op.flow_lpm), abs=1e-4
    )
    # Hand check: 3 × K = 3 · 1.58/√3 → about 6.7 L/min at about 6.1 bar
    assert op.flow_lpm == pytest.approx(6.7, abs=0.1)


def test_more_nozzles_lower_pressure_on_a_centrifugal_curve():
    curve = pumps.PumpCurve("p", [(0, 7.0), (50, 0.0)])
    n = nozzles.iso_agricultural("08")
    p3 = pumps.operating_point(curve, [n] * 3).nozzle_pressure_bar
    p9 = pumps.operating_point(curve, [n] * 9).nozzle_pressure_bar
    assert p9 < p3


def test_plunger_pump_pressure_set_by_nozzles():
    pump = pumps.PositiveDisplacementPump("triplex", flow_lpm=20, max_pressure_bar=200)
    nz = [nozzles.pressure_washer("25040")] * 2  # 10 L/min each needs ~120 bar
    op = pumps.operating_point(pump, nz)
    assert op.flow_lpm == pytest.approx(20)
    assert op.nozzle_pressure_bar == pytest.approx(nz[0].pressure_for_flow(10))


def test_plunger_pump_unloads_when_nozzles_are_too_small():
    pump = pumps.PositiveDisplacementPump("triplex", flow_lpm=40, max_pressure_bar=150)
    nz = [nozzles.pressure_washer("25010")]
    op = pumps.operating_point(pump, nz)
    assert op.pump_pressure_bar == pytest.approx(150)
    assert op.flow_lpm == pytest.approx(nz[0].flow(150), rel=1e-4)


def test_pump_too_weak_gives_zero_flow():
    curve = pumps.PumpCurve("p", [(0, 2.0), (10, 0.0)])
    op = pumps.operating_point(curve, [nozzles.iso_agricultural("04")], static_bar=3.0)
    assert op.flow_lpm == 0


def test_power_by_hand():
    # 100 bar × 40 L/min = 1e7 Pa × 6.667e-4 m³/s = 6.67 kW
    assert power.hydraulic_power_kw(40, 100) == pytest.approx(6.667, rel=1e-3)
    assert power.select_motor_hp(6.667 / 0.85) == 15


def test_heating_by_hand():
    # 10 L/min heated 35 K: 0.1663 kg/s · 4.186 · 35 = 24.4 kW
    assert thermal.heating_power_kw(10, 35) == pytest.approx(24.37, rel=1e-3)
    assert thermal.recirculated_heating_kw(10, 0.1, 35) == pytest.approx(2.437, rel=1e-3)
    assert thermal.tank_heatup_hours(1000, 35, 12) == pytest.approx(3.39, rel=1e-2)

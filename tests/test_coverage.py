import math

import pytest

from rinsekit.spray.coverage import layout_bar, spray_width


def test_spray_width_by_hand():
    # 40° at 25 cm: 2 · 0.25 · tan 20° = 0.182 m
    assert spray_width(0.25, 40) == pytest.approx(0.18199, rel=1e-4)


def test_tilt_lengthens_the_path():
    assert spray_width(0.2, 25, tilt_deg=60) == pytest.approx(2 * spray_width(0.2, 25))


def test_single_nozzle_when_footprint_covers_everything():
    lay = layout_bar(0.5, 0.5, 110)
    assert lay.nozzle_count == 1


def test_layout_respects_minimum_overlap():
    lay = layout_bar(1.0, 0.25, 40, overlap=0.3)
    assert lay.overlap_fraction >= 0.3 - 1e-9
    # first and last footprints reach the edges
    covered = lay.footprint_width_m + lay.spacing_m * (lay.nozzle_count - 1)
    assert covered == pytest.approx(1.0)


def test_layout_count_by_hand():
    # width 0.182, max spacing 0.182·0.7 = 0.1274 → ceil((1 − 0.182)/0.1274) + 1 = 8
    assert layout_bar(1.0, 0.25, 40, overlap=0.3).nozzle_count == 8


def test_solid_stream_cannot_be_laid_out():
    with pytest.raises(ValueError):
        layout_bar(1.0, 0.2, 0)


def test_invalid_overlap():
    with pytest.raises(ValueError):
        layout_bar(1.0, 0.2, 40, overlap=1.0)


def test_width_grows_linearly_with_distance():
    assert spray_width(0.4, 65) / spray_width(0.2, 65) == pytest.approx(2.0)
    assert not math.isnan(spray_width(0.1, 1))

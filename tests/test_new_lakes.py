"""New lakes behind blocked rivers (research/new_lakes.py: it failed its test and is not part of the monitoring)."""

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "research"))
from new_lakes import drainage, find, possible_lakes, score  # noqa: E402

RES = 30.0


@pytest.fixture(scope="module")
def valley():
    """A V-shaped valley, 200 cells long, that falls 1 m per cell to the south, with a shallow pit in the river."""
    r, c = np.mgrid[0:200, 0:121]
    dem = 3000.0 + (200 - r) * 1.0 + np.abs(c - 60) * 6.0
    dem[100, 60] -= 5
    return dem, possible_lakes(dem, RES)


def _lake(dem, dam_row, depth):
    r = np.arange(200)[:, None]
    return (r <= dam_row) & (dem < dem[dam_row, 60] + depth)


def _images(dem, wet, rng, drop=8.0):
    before = -7 + rng.normal(0, 1.2, dem.shape)
    now = -7 + rng.normal(0, 1.2, dem.shape)
    now[wet] -= drop
    return before, now


def test_water_runs_down_the_valley(valley):
    dem, _ = valley
    filled, to, count = drainage(dem)
    assert (filled >= dem - 1e-9).all() and filled[100, 60] > dem[100, 60]  # the pit is filled
    assert count[199, 60] > 0.8 * dem.size  # the rest leaves the area beside the river
    r, c = divmod(int(to[150, 60]), dem.shape[1])
    assert r == 151 and abs(c - 60) <= 1


def test_a_new_lake_is_found_with_its_size(valley):
    dem, lakes = valley
    wet = _lake(dem, 150, 33.0)
    before, now = _images(dem, wet, np.random.default_rng(1))
    found = find(lakes, before, now, limit_db=4.0)
    assert len(found) == 1
    m = lakes.mask(found[0].index)
    assert (m & wet).sum() / (m | wet).sum() > 0.8
    assert found[0].area_m2 == pytest.approx(wet.sum() * RES**2, rel=0.25)


def test_what_is_not_a_lake_is_not_reported(valley):
    dem, lakes = valley
    rng = np.random.default_rng(2)
    r, c = np.mgrid[0:200, 0:121]
    cases = {"nothing": np.zeros(dem.shape, bool), "wet snow everywhere": np.ones(dem.shape, bool),
             "wet snow above a line": dem > 3150, "a patch on the slope": (abs(r - 80) < 12) & (abs(c - 85) < 12),
             "one side of the valley": c > 60, "wet snow on the whole valley floor": abs(c - 60) < 8}
    for name, wet in cases.items():
        before, now = _images(dem, wet, rng)
        assert find(lakes, before, now, limit_db=4.0) == [], name


def test_ground_that_was_dark_before_is_blind_not_dry(valley):
    dem, lakes = valley
    wet = _lake(dem, 150, 33.0)
    before, now = _images(dem, wet, np.random.default_rng(3))
    before[:, 40:80] = now[:, 40:80] = -22.0  # radar shadow over the river
    s, testable = score(lakes, before, now)
    inside = [k for k in range(len(lakes)) if wet.ravel()[lakes.of(k)].all()]
    assert inside and np.isnan(s[inside]).all() and testable[inside].max() < 0.6


def test_no_lake_on_a_glacier(valley):
    dem, _ = valley
    ice = np.zeros(dem.shape, bool)
    ice[:120] = True
    lakes = possible_lakes(dem, RES, ice)
    assert len(lakes) and (lakes.outlet // dem.shape[1] >= 120).all()


def test_flat_ground_and_missing_data_do_not_break_it():
    dem = np.full((60, 60), 1000.0)
    lakes = possible_lakes(dem, RES)
    empty = np.full(dem.shape, np.nan)
    assert find(lakes, empty, empty, 4.0) == []

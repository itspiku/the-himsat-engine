"""Slip tracking on synthetic radar images with a known answer."""

import numpy as np
import pytest
from scipy import ndimage
from scipy.optimize import brentq

from himsat.detect import slip as S

RES = 10.0


def _scene(rng, truth, noise=1.0):
    return truth + rng.normal(0, noise, truth.shape)


def _setup(rng, n_ref=12, shape=(240, 240)):
    truth = 4 * ndimage.gaussian_filter(rng.normal(size=shape), 1.5) / 0.19
    b = S.ReferenceBuilder(shape)
    for _ in range(n_ref):
        b.add(S.condition(_scene(rng, truth)))
    return truth, b.build(RES)


def _move(truth, east_m, north_m):
    return ndimage.shift(truth, (-north_m / RES, east_m / RES), order=3, mode="nearest")


@pytest.mark.parametrize(("slope", "aspect"), [(35, 79), (25, 259), (35, 349), (30, 120), (0, 200)])
def test_path_agrees_with_terrain_correction_done_from_first_principles(slope, aspect):
    """Where is a point drawn after it slid down a plane? Solved from range and flight position, without our formula."""
    incidence, look = np.radians(39.0), np.radians(79.0)
    b, a = np.radians(slope), np.radians(aspect)
    down, across = np.array([np.sin(a), np.cos(a)]), np.array([np.sin(look), np.cos(look)])
    along = np.array([-across[1], across[0]])
    satellite = np.array([*(-across * 693e3 * np.tan(incidence)), 693e3])

    def ground(p):  # the terrain model
        return np.array([*p, -np.tan(b) * (p @ down)])

    moved = ground(4.0 * np.cos(b) * down)  # 4 m of slip along the slope
    seen_range, seen_along = np.linalg.norm(moved - satellite), moved[:2] @ along
    u = brentq(lambda x: np.linalg.norm(ground(x * across + seen_along * along) - satellite) - seen_range, -40, 40)
    drawn = (u * across + seen_along * along) / 4.0
    assert np.array(S.slip_path(np.array(float(slope)), np.array(float(aspect)))) == pytest.approx(drawn, abs=1e-3)


def test_layover_and_shadow_are_hidden():
    def seen(slope, aspect):
        return bool(S.radar_visible(np.array(slope), np.array(aspect), 39.0, 79.0))

    assert seen(35.0, 259.0) and not seen(45.0, 259.0)  # facing the radar: hidden once steeper than the line of sight
    assert seen(45.0, 79.0) and not seen(55.0, 79.0)  # facing away: hidden once the sight line misses it
    assert seen(70.0, 349.0)  # along the flight line neither happens


@pytest.mark.parametrize("slip", [0.0, 0.5, 2.0])
def test_recovers_sub_pixel_slip(slip):
    rng = np.random.default_rng(3)
    truth, ref = _setup(rng)
    pe, pn = np.full(truth.shape, 0.8, "float32"), np.full(truth.shape, -0.6, "float32")
    lab, shp = S.base_labels(truth.shape, 60)
    est = []
    for _ in range(12):
        img = S.condition(_scene(rng, _move(truth, 0.8 * slip, -0.6 * slip)))
        r = S.solve_slip(S.accumulate(img, ref, pe, pn, np.ones(truth.shape, bool), lab, shp))
        est.append(r["slip"])
    assert np.nanmean(est) == pytest.approx(slip, abs=0.12)


def test_coregistration_shift_is_removed():
    rng = np.random.default_rng(4)
    truth, ref = _setup(rng)
    pe, pn = np.full(truth.shape, 1.0, "float32"), np.zeros(truth.shape, "float32")
    lab, shp = S.base_labels(truth.shape, 60)
    img = S.condition(_scene(rng, _move(truth, 1.5, 1.0), 0.5))
    s = S.accumulate(img, ref, pe, pn, np.ones(truth.shape, bool), lab, shp)
    te, tn, gain = S.solve_shift(s)
    assert (te, tn) == pytest.approx((1.5, 1.0), abs=0.15)
    assert abs(np.nanmean(S.solve_slip(s, (te, tn))["slip"])) < 0.1


def test_pooling_equals_solving_the_larger_cell():
    rng = np.random.default_rng(5)
    truth, ref = _setup(rng, shape=(180, 180))
    pe, pn = np.ones(truth.shape, "float32"), np.zeros(truth.shape, "float32")
    img = S.condition(_scene(rng, truth))
    use = np.ones(truth.shape, bool)
    lab, shp = S.base_labels(truth.shape, 60)
    small = S.solve_slip(S.pool(S.accumulate(img, ref, pe, pn, use, lab, shp), 3))
    lab1, shp1 = S.base_labels(truth.shape, 180)
    big = S.solve_slip(S.accumulate(img, ref, pe, pn, use, lab1, shp1))
    assert small["slip"][1, 1] == pytest.approx(big["slip"][0, 0], rel=1e-6)


def test_unrelated_image_gives_no_measurement():
    rng = np.random.default_rng(6)
    truth, ref = _setup(rng)
    other = S.condition(4 * ndimage.gaussian_filter(rng.normal(size=truth.shape), 1.5) / 0.19)
    lab, shp = S.base_labels(truth.shape, 60)
    one = np.ones(truth.shape, "float32")
    r = S.solve_slip(S.accumulate(other, ref, one, 0 * one, one > 0, lab, shp))
    assert np.isnan(r["slip"]).mean() > 0.8

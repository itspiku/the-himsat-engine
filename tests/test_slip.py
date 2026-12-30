"""Slip tracking on synthetic radar images with a known answer."""

import numpy as np
import pytest
from scipy import ndimage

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


def test_sensitivity_depends_on_which_way_the_slope_faces():
    away = S.slip_sensitivity(np.array(35.0), np.array(79.0), 39.0, 79.0)
    facing = S.slip_sensitivity(np.array(35.0), np.array(259.0), 39.0, 79.0)
    assert np.hypot(*away) == pytest.approx(np.cos(np.radians(35)) + np.sin(np.radians(35)) / np.tan(np.radians(39)), rel=1e-4)
    assert np.hypot(*facing) < 0.15  # nearly invisible: horizontal and vertical motion cancel
    # flat ground: apparent shift equals the horizontal motion, whatever the geometry
    flat = S.slip_sensitivity(np.array(0.0), np.array(120.0), 39.0, 281.0)
    assert flat[0] == pytest.approx(np.sin(np.radians(120)), abs=1e-5)
    assert flat[1] == pytest.approx(np.cos(np.radians(120)), abs=1e-5)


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

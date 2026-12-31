import numpy as np
import pytest

from himsat.detect import slip_series as T
from himsat.detect.slip import slip_sensitivity


def _geometry(rng, shape=(30, 30)):
    slope, aspect = rng.uniform(20, 45, shape), rng.uniform(0, 360, shape)
    return (*slip_sensitivity(slope, aspect, 39.0, 79.7), rng.uniform(3000, 6000, shape))


def test_common_mode_removes_scene_errors_but_keeps_one_moving_slope():
    rng = np.random.default_rng(1)
    pe, pn, elev = _geometry(rng)
    p2 = np.maximum(pe**2 + pn**2, 0.05)
    h = (elev - elev.mean()) / 1000
    y = ((pe * (1.0 + 0.8 * h) + pn * -0.5) / p2)[None] + rng.normal(0, 0.05, (1, 30, 30))
    y[0, 12, 12] += 3.0
    out = T.remove_common_mode(y, np.full(y.shape, 0.2), pe, pn, elev)
    assert T.nmad(out[0].ravel()) < 0.07
    assert out[0, 12, 12] == pytest.approx(3.0, abs=0.2)


def test_causal_residual_ignores_steady_creep_and_never_uses_the_future():
    rng = np.random.default_rng(2)
    days = np.arange(0, 1000, 12.0)
    y = 0.5 * days[:, None, None] / 365.25 + rng.normal(0, 0.3, (days.size, 4, 4))
    res, sd = T.causal_residual(y, days)
    assert abs(np.nanmean(res[40:])) < 0.12
    changed = y.copy()
    changed[60:] += 5
    res2, _ = T.causal_residual(changed, days)
    np.testing.assert_allclose(res[:60], res2[:60])
    assert np.nanmin(res2[60]) > 4
    assert np.isnan(res[:12]).all() and (sd[40:] > 0).all()


def test_merge_looks_weights_polarisations_and_sorts_passes():
    d = np.array([10.0, 22.0])
    one = np.ones((2, 1, 1))
    m = T.merge_looks({"R019": [(d, 1.0 * one, 1.0 * one), (d, 3.0 * one, 1.0 * one)], "R085": [(np.array([15.0]), one[:1], one[:1])]})
    assert list(m["day"]) == [10.0, 15.0, 22.0]
    assert m["slip"][0, 0, 0] == pytest.approx(2.0)
    assert m["z"][0, 0, 0] == pytest.approx(2.0 * np.sqrt(2))


def test_solve_series_matches_the_direct_solution():
    from himsat.detect import slip as S

    rng = np.random.default_rng(3)
    full = np.zeros((len(S.SUM_NAMES), 2, 2))
    n = 400
    r, q = rng.normal(size=(2, 2, n)), rng.normal(size=(2, 2, n))
    d = 0.9 * r - 0.9 * 1.5 * q + rng.normal(0, 0.1, r.shape)
    vals = {"n": 0 * r + 1, "w": 0 * r + 1, "r": r, "d": d, "rr": r * r, "rd": r * d, "dd": d * d, "q": q, "qq": q * q,
            "qr": q * r, "qd": q * d}
    for k, v in vals.items():
        full[S.SUM_NAMES.index(k)] = v.sum(-1)
    direct = S.solve_slip(S.SlipSums(full))
    kept = np.stack([full[S.SUM_NAMES.index(k)] for k in T.KEEP])[None]
    np.testing.assert_allclose(T.solve_series(kept, 1)["slip"][0], direct["slip"])
    assert direct["slip"] == pytest.approx(1.5 * np.ones((2, 2)), abs=0.05)


def _scene(seed=0, n=120, units=400, sd=0.4):
    """Quiet slopes, seen every 12 days, that all jump by their own amount when the geocoding changes."""
    from himsat.detect.slip_series import shared_mode_scores

    rng = np.random.default_rng(seed)
    days = np.arange(n) * 12.0
    y = rng.normal(0, sd, (n, units, 1))
    y[70:] += rng.normal(0, 3.0, (units, 1))
    return shared_mode_scores, days, y


def test_shared_modes_absorb_a_geocoding_jump():
    f, days, y = _scene()
    res, sd = f(y, days, modes=3)
    raw, raw_sd = f(y, days, modes=0)
    after = slice(75, 100)
    assert np.nanmean(np.abs(raw[after] / raw_sd[after]) > 3) > 0.05
    assert np.nanmean(np.abs(res[after] / sd[after]) > 3) < 0.02
    assert 0.8 < np.nanstd(res[after] / sd[after]) < 1.25
    assert np.isnan(res[70]).all()  # the first image of a new version is not scored


def test_shared_modes_keep_the_motion_of_a_single_slope():
    f, days, y = _scene(1)
    moved = y.copy()
    moved[100:, 7] += 2.0
    a, b = f(y, days)[0], f(moved, days)[0]
    gain = (b - a)[100:104, 7, 0]
    assert np.all(gain > 1.7)
    others = np.delete(np.arange(400), 7)
    assert np.nanmax(np.abs((b - a)[100:104][:, others])) < 0.3


def test_shared_modes_use_no_later_image():
    f, days, y = _scene(2)
    later = y.copy()
    later[90:] += 5.0 * np.random.default_rng(3).normal(size=y[90:].shape)
    np.testing.assert_allclose(f(y, days)[0][:90], f(later, days)[0][:90], equal_nan=True)


def test_a_small_scene_keeps_the_motion_of_a_large_part():
    from himsat.detect.slip_series import shared_mode_scores

    rng = np.random.default_rng(4)
    y = rng.normal(0, 0.2, (80, 60, 1))
    y[70:, :9] += 3.0
    res, _ = shared_mode_scores(y, np.arange(80) * 12.0)
    assert np.nanmedian(res[70:74, :9]) > 2.5


def test_version_breaks_are_dated_and_single_slopes_are_not_breaks():
    from himsat.detect.slip_series import version_breaks

    _, _, y = _scene(6)
    assert version_breaks(y) == [70]
    quiet = np.random.default_rng(7).normal(0, 0.4, (100, 400, 1))
    quiet[60:, :5] += 8.0
    assert version_breaks(quiet) == []


def test_levelling_removes_the_jump_and_keeps_later_motion():
    from himsat.detect.slip_series import level_breaks, version_breaks

    _, _, y = _scene(8)
    y[80:, 3] += 2.0
    out, spent, widen = level_breaks(y, version_breaks(y))
    assert np.std(np.median(out[75:], axis=0) - np.median(out[:70], axis=0)) < 0.45  # was 3 m
    assert np.median(out[80:, 3]) - np.median(out[73:80, 3]) > 1.5
    assert spent.sum() == 3 and spent[70]
    assert widen[69] == 1 and 1.2 < widen[80] < 1.6


def test_alternating_satellites_are_brought_to_one_level():
    from himsat.detect.slip_series import join_versions

    rng = np.random.default_rng(11)
    y = rng.normal(0, 0.3, (90, 400, 1))
    sat = np.array(["S1A"] * 60 + ["S1C", "S1A"] * 15)
    y[sat == "S1C"] += rng.normal(0, 3.0, (400, 1))
    y[80:, 5] += 3.0
    out, spent, widen, new = join_versions(y, np.full(90, 0.7), sat)
    c = (sat == "S1C") & ~spent
    assert spent.sum() == 3 and new == [60]
    assert np.std(np.median(out[c], axis=0) - np.median(out[:60], axis=0)) < 0.4  # was 3 m
    assert np.median(out[82:, 5]) > 2.0  # motion that both satellites see survives
    assert (widen[c] > 1).all() and (widen[sat == "S1A"] == 1).all()


def test_a_satellite_with_too_few_images_is_left_out():
    from himsat.detect.slip_series import join_versions

    y = np.random.default_rng(12).normal(0, 0.3, (40, 400, 1))
    out, *_ = join_versions(y, np.full(40, 0.7), np.array(["S1A"] * 38 + ["S1D"] * 2))
    assert np.isnan(out[38:]).all() and np.isfinite(out[:38]).all()


def test_snow_melt_is_removed_but_a_single_changed_slope_stays():
    from himsat.detect.slip_series import remove_height_pattern

    rng = np.random.default_rng(3)
    elev = rng.uniform(3500, 6000, (20, 30))
    pe, pn = rng.uniform(-1, 1, (2, 20, 30))
    v = rng.normal(0, 0.3, (40, 20, 30)) + rng.normal(0, 2, (20, 30))
    v[30:] += 4 * np.clip((5000 - elev) / 1000, 0, None) + 2 * pn  # melt from below, sunny side first
    v[35:, 7, 7] += 6
    out = remove_height_pattern(v, pe, pn, elev, np.array(["S1A"] * 40))
    rest = np.ones((20, 30), bool)
    rest[7, 7] = False
    assert np.abs(np.median(out[35:], axis=0)[rest]).mean() < 0.5
    assert np.median(out[35:, 7, 7]) > 4.5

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

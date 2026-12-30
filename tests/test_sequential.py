import numpy as np
import pytest

from himsat.risk.sequential import ConformalSR, bet, budget_threshold, looks_to_alarm, poisson_interval


def _alarm_times(scores, threshold, **kw):
    d = ConformalSR(scores.shape[1], **kw)
    first = np.full(scores.shape[1], -1)
    for t, row in enumerate(scores):
        hit = (d.update(row) >= threshold) & (first < 0)
        first[hit] = t
    return first


@pytest.mark.parametrize("kappa", [0.1, 0.25, 0.5])
@pytest.mark.parametrize("n", [31, 120])
def test_bet_is_a_fair_e_value_for_every_history_length(kappa, n):
    ranks = np.arange(1, n + 1) / n  # all ranks equally likely when nothing changed
    assert bet(ranks, kappa).mean() <= 1.0


@pytest.mark.parametrize("noise", ["normal", "heavy", "skewed"])
def test_false_alarms_stay_within_budget_for_any_noise_shape(noise):
    rng = np.random.default_rng(1)
    shape = (30 + 90, 4000)  # history, then one year of looks
    x = {"normal": rng.normal(size=shape), "heavy": rng.standard_t(1.5, size=shape),
         "skewed": rng.exponential(size=shape)}[noise]
    b = budget_threshold(4000, 90, 40)
    assert (_alarm_times(x, b) >= 0).sum() <= 40 + 3 * np.sqrt(40)


def test_fixed_z_rule_breaks_the_same_budget():
    x = np.random.default_rng(2).standard_t(4, size=(90, 4000))
    assert (x >= 3).any(axis=0).sum() > 10 * 40


def test_accelerating_slope_alarms_and_quiet_neighbours_do_not():
    rng = np.random.default_rng(3)
    x = rng.normal(size=(160, 50))
    x[140:, 7] += np.linspace(0.5, 8, 20)
    first = _alarm_times(x, budget_threshold(3000, 90, 5))
    assert 140 < first[7] < 160
    assert (np.delete(first, 7) < 0).all()


def test_missing_looks_are_ignored():
    rng = np.random.default_rng(4)
    x = rng.normal(size=(80, 1))
    gaps = np.full((160, 1), np.nan)
    gaps[::2] = x
    a, b = ConformalSR(1), ConformalSR(1)
    for r in x:
        a.update(r)
    for r in gaps:
        b.update(r)
    assert a.evidence == pytest.approx(b.evidence)


def test_threshold_delay_and_interval():
    assert budget_threshold(3000, 90, 5) == 54000
    with pytest.raises(ValueError):
        budget_threshold(0, 90, 5)
    assert 4 <= looks_to_alarm(54000, 150) <= 7
    lo, hi = poisson_interval(0, 1000)
    assert lo == 0 and hi == pytest.approx(3.689 / 1000, rel=1e-3)


def _passes(seed, n=600, k=200, common=0.6):
    """Heavy-tailed scores that share most of their noise across slopes."""
    rng = np.random.default_rng(seed)
    return common * rng.standard_t(4, (n, 1)) + (1 - common) * rng.standard_t(4, (n, k))


def test_network_threshold_keeps_the_budget_for_dependent_heavy_tailed_slopes():
    from himsat.risk.sequential import network_thresholds, own_spread, short_average

    looks, budget, alarms, seen = 90.0, 5.0, 0, 0
    for seed in range(12):
        s = short_average(_passes(seed), 3)
        lv = np.where(np.isfinite(s), s / own_spread(s), -np.inf)
        thr = network_thresholds(lv, looks, budget)
        ok = np.isfinite(thr)
        alarms += int((lv.max(axis=1)[ok] > thr[ok]).sum())
        seen += int(ok.sum())
    assert 0.4 * budget < alarms / seen * looks < 1.4 * budget


def test_short_average_finds_a_brief_acceleration():
    from himsat.risk.sequential import network_thresholds, own_spread, short_average

    z = np.random.default_rng(5).normal(size=(300, 500))
    z[280:, 42] += np.linspace(1, 8, 20)
    s = short_average(z, 3)
    lv = np.where(np.isfinite(s), s / own_spread(s), -np.inf)
    hit = lv > network_thresholds(lv, 90, 5)[:, None]
    assert hit[285:295, 42].any()
    assert np.delete(hit[280:], 42, axis=1).any(axis=1).mean() < 0.2


def test_network_threshold_ignores_the_future():
    from himsat.risk.sequential import network_thresholds, short_average

    z = _passes(9, n=200)
    later = z.copy()
    later[150:] *= 10
    a, b = (network_thresholds(short_average(x, 3), 90, 5) for x in (z, later))
    np.testing.assert_array_equal(a[:151], b[:151])

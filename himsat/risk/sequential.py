"""Sequential alarms with a false-alarm budget for a whole network of slopes.

Asking "is z ≥ 3?" for thousands of slopes on every satellite pass produces false alarms without
limit: each extra look and each extra slope is another chance to be fooled. This module replaces it
with evidence that accumulates and a threshold derived from the number of false alarms per year that
the duty officers can accept.

**Evidence per look.** The new measurement of a slope is ranked against the history of that same
slope. If nothing has changed, every rank is equally likely, whatever the shape of the noise. The rank
gives a conformal p-value ``p``, and the bet ``f(p) = κ·p^(κ−1)`` pays out only when ``p`` is small. Its
expected value is at most 1 when nothing has changed, so it is an e-value.

**Accumulation.** Shiryaev–Roberts recursion ``M ← f(p)·(M + 1)``, averaged over several κ. This is an
e-detector (Shin, Ramdas & Rinaldo, arXiv:2203.03532). For threshold b, the probability of a false alarm
within the first n looks is at most n/b (Ramdas, arXiv:2612.19498).

**Budget.** With K slopes looked at n times a year, the expected number of false alarms in a year is
therefore at most ``K·n/b``, however strongly the slopes depend on each other. To tolerate F of them,
set ``b = K·n/F``.

The guarantee assumes that a quiet slope's scores are exchangeable in time. Snow, seasons and slow creep
break that to some degree, so the budget is *nominal*, and the real false-alarm rate must be audited on
quiet years (``research/experiments.py audit``).

**Short signals.** Slopes that fail usually speed up only in their last weeks. For such short signals the mean of
the last few passes finds more than slow accumulation does. :func:`network_thresholds` calibrates it: the
largest value over the whole network at each pass is ranked against the largest values of earlier passes.
If quiet passes are exchangeable in time, the share of passes with a false alarm is at most the chosen one,
however many slopes there are and however they depend on each other.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

KAPPAS = (0.1, 0.25, 0.5)


def budget_threshold(n_slopes: int, looks_per_year: float, false_alarms_per_year: float) -> float:
    """Alarm threshold that keeps the expected number of false alarms per year within the budget."""
    if min(n_slopes, looks_per_year, false_alarms_per_year) <= 0:
        raise ValueError("slopes, looks and budget must be positive")
    return max(1.0, n_slopes * looks_per_year / false_alarms_per_year)


def bet(p: np.ndarray, kappa: float) -> np.ndarray:
    """κ·p^(κ−1): integrates to 1 over (0, 1) and decreases in p."""
    return kappa * np.power(p, kappa - 1.0)


@dataclass
class ConformalSR:
    """Vectorised detector for ``n`` slopes. Feed one score per slope and look; NaN means "not seen"."""

    n: int
    min_history: int = 30
    max_history: int = 400
    kappas: tuple[float, ...] = KAPPAS
    m: np.ndarray = field(init=False)
    count: np.ndarray = field(init=False)
    history: np.ndarray = field(init=False)

    def __post_init__(self) -> None:
        self.m = np.zeros((len(self.kappas), self.n))
        self.count = np.zeros(self.n, dtype=int)
        self.history = np.full((self.max_history, self.n), np.nan, dtype="float32")

    @property
    def evidence(self) -> np.ndarray:
        return self.m.mean(axis=0)

    def p_value(self, score: np.ndarray) -> np.ndarray:
        """Rank of the new score among the slope's own past scores (1/(t+1) = highest ever)."""
        with np.errstate(invalid="ignore"):
            above = (self.history >= score[None, :]).sum(axis=0)
        return (above + 1.0) / (np.minimum(self.count, self.max_history) + 1.0)

    def update(self, score: np.ndarray) -> np.ndarray:
        """Add one look and return the evidence. Alarm where it reaches the budget threshold."""
        score = np.asarray(score, dtype="float32")
        seen = np.isfinite(score)
        ready = seen & (self.count >= self.min_history)
        if ready.any():
            p = np.where(ready, self.p_value(np.where(seen, score, 0.0)), 1.0)
            for k, kappa in enumerate(self.kappas):
                self.m[k] = np.where(ready, bet(p, kappa) * (self.m[k] + 1.0), self.m[k])
        idx = np.flatnonzero(seen)
        self.history[self.count[idx] % self.max_history, idx] = score[idx]
        self.count[idx] += 1
        return self.evidence

    def reset(self, where: np.ndarray) -> None:
        """Start again after an alarm has been handled. The slope's history is kept."""
        self.m[:, where] = 0.0


def short_average(z: np.ndarray, passes: int = 3) -> np.ndarray:
    """Standardised mean of each slope's last ``passes`` scores, at every pass on which it was seen.

    ``z``: (pass, slope). Slopes not seen at a pass, or with too few scores so far, are −inf there.
    """
    out = np.full(z.shape, -np.inf)
    last = np.full((passes, z.shape[1]), np.nan)
    for t, s in enumerate(z):
        ok = np.isfinite(s)
        last[1:, ok] = last[:-1, ok]
        last[0, ok] = s[ok]
        v = last.sum(axis=0) / np.sqrt(passes)
        out[t] = np.where(ok & np.isfinite(v), v, -np.inf)
    return out


def own_spread(s: np.ndarray, quantile: float = 0.9, min_passes: int = 15) -> np.ndarray:
    """How much wider than normal each slope's past values spread (≥ 1), using earlier passes only.

    Restless slopes then need stronger motion to alarm and do not raise the bar for all others. The first
    ``min_passes`` rows are infinite: nothing can alarm before there is a past.
    """
    normal = 1.2815515655446004  # 90 % quantile of the standard normal
    out = np.full(s.shape, np.inf)
    past = np.where(np.isfinite(s), s, np.nan)
    for t in range(min_passes, len(s)):
        seen = np.isfinite(past[:t]).any(axis=0)
        q = np.full(s.shape[1], normal)
        if seen.any():
            q[seen] = np.nanquantile(past[:t, seen], quantile, axis=0)
        out[t] = np.maximum(q / normal, 1.0)
    return out


def slope_scores(z: np.ndarray, passes: int = 3) -> np.ndarray:
    """What is compared with the network threshold: the short average over the slope's own past spread."""
    s = short_average(z, passes)
    return np.where(np.isfinite(s), np.where(np.isfinite(s), s, 0.0) / own_spread(s), -np.inf)


def network_thresholds(level: np.ndarray, looks_per_year: float, false_alarms_per_year: float,
                       first: int = 15) -> np.ndarray:
    """Alarm threshold of every pass from the network maxima of the passes before it.

    An alarm needs a value above the k-th largest earlier maximum, k = ⌊α(n+1)⌋ with α = alarms per pass.
    With too few earlier passes (n < 1/α − 1) the threshold is infinite.
    """
    if min(looks_per_year, false_alarms_per_year) <= 0:
        raise ValueError("looks and budget must be positive")
    alpha, top = min(false_alarms_per_year / looks_per_year, 1.0), level.max(axis=1)
    out = np.full(len(level), np.inf)
    for t in range(first, len(level)):
        past = np.sort(top[first:t][np.isfinite(top[first:t])])[::-1]
        k = int(np.floor(alpha * (len(past) + 1) + 1e-9))
        if k >= 1 and len(past):
            out[t] = past[min(k, len(past)) - 1]
    return out


def looks_to_alarm(threshold: float, history: int, kappas: tuple[float, ...] = KAPPAS) -> int:
    """Fewest consecutive record-high looks that can raise an alarm: the best possible delay."""
    m, p = np.zeros(len(kappas)), 1.0 / (history + 1.0)
    for look in range(1, 1000):
        m = np.array([bet(np.array(p), k) for k in kappas]) * (m + 1.0)
        if m.mean() >= threshold:
            return look
    return 1000


def poisson_interval(count: int, exposure: float, level: float = 0.95) -> tuple[float, float]:
    """Exact (Garwood) interval for an event rate, e.g. false alarms per slope-year."""
    from scipy.stats import chi2

    a = 1 - level
    lo = chi2.ppf(a / 2, 2 * count) / 2 if count else 0.0
    return float(lo / exposure), float(chi2.ppf(1 - a / 2, 2 * count + 2) / 2 / exposure)

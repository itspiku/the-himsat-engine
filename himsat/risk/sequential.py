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
quiet years (``research/audit.py``).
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

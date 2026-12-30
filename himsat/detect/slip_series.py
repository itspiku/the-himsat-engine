"""Slip time series: from per-date sums to one comparable score per slope and satellite pass.

The steps after :mod:`himsat.detect.slip`, all strictly causal (a date is judged only by earlier dates):

1. solve the pooled sums of every date for slip,
2. remove the error shared by the whole scene (orbit, atmosphere), which varies smoothly with height,
3. subtract each slope's own level and steady creep, predicted from its past, and scale by its past scatter,
4. merge the two polarisations of a pass.

The scores feed :class:`himsat.risk.sequential.ConformalSR`.
"""

from __future__ import annotations

import numpy as np

from himsat.detect.slip import SUM_NAMES, SlipSums, pool, solve_slip

# sums kept per date and base cell (the shift terms are dropped once co-registration is removed)
KEEP = ("n", "w", "r", "d", "rr", "rd", "dd", "q", "qq", "qr", "qd")


def solve_series(sums: np.ndarray, size: int) -> dict[str, np.ndarray]:
    out = []
    for a in sums:
        full = np.zeros((len(SUM_NAMES), *a.shape[1:]))
        for i, k in enumerate(KEEP):
            full[SUM_NAMES.index(k)] = a[i]
        out.append(solve_slip(pool(SlipSums(full), size)))
    return {k: np.stack([o[k] for o in out]) for k in out[0]}


def remove_common_mode(y: np.ndarray, se: np.ndarray, pe: np.ndarray, pn: np.ndarray, elev: np.ndarray,
                       order: int = 1) -> np.ndarray:
    """Subtract the error field shared by the whole scene: a shift that varies smoothly with height.

    Orbit and atmosphere errors move the image by δ(elevation). A cell reads that as slip p·δ/|p|².
    Fitted robustly over all cells of one date, so one moving slope cannot influence it.
    """
    if order < 0:
        return y.copy()
    out = y.copy()
    p2 = np.maximum(pe**2 + pn**2, 0.05)
    h = (elev - np.nanmean(elev)) / 1000.0
    cols = [a / p2 * h**k for k in range(order + 1) for a in (pe, pn)]
    x = np.stack(cols, -1)
    for t in range(len(y)):
        ok = np.isfinite(y[t]) & np.isfinite(se[t])
        if ok.sum() < 50:
            continue
        a, b = x[ok], y[t][ok]
        w = 1.0 / np.maximum(se[t][ok], 0.05)
        for _ in range(8):
            c, *_ = np.linalg.lstsq(a * w[:, None], b * w, rcond=None)
            r = b - a @ c
            s = 1.4826 * np.median(np.abs(r)) + 1e-6
            w = 1.0 / np.maximum(se[t][ok], 0.05) * np.sqrt(np.minimum(1.0, 1.5 * s / np.maximum(np.abs(r), 1e-9)))
        out[t] = y[t] - x @ c
    return out


def nmad(x: np.ndarray, axis: int = 0) -> np.ndarray:
    return 1.4826 * np.nanmedian(np.abs(x - np.nanmedian(x, axis=axis, keepdims=True)), axis=axis)


def causal_residual(y: np.ndarray, days: np.ndarray, *, window: float = 730.0, gap: float = 0.0, min_n: int = 12,
                    trend_prior: float = 1.0, prior_sd: float = 0.5) -> tuple[np.ndarray, np.ndarray]:
    """Residual and scale of each position given only earlier ones on the same track.

    Prediction = robust level + shrunken linear trend (``trend_prior`` = prior SD of steady creep, m/yr).
    The scale is the past robust scatter, pulled towards ``prior_sd`` when the history is short.
    """
    t_n, shp = len(days), y.shape[1:]
    res, sd = np.full(y.shape, np.nan), np.full(y.shape, np.nan)
    for t in range(t_n):
        k = np.flatnonzero((days < days[t] - gap) & (days >= days[t] - window))
        if len(k) < min_n:
            continue
        past, x = y[k], (days[k] - days[t]) / 365.25
        n = np.isfinite(past).sum(axis=0)
        scale = np.sqrt((n * nmad(past)**2 + 5 * prior_sd**2) / (n + 5))
        w = np.isfinite(past) * 1.0
        level, trend = np.nanmedian(past, axis=0), np.zeros(shp)
        for _ in range(4):  # Huber-weighted ridge regression, all cells at once
            r = np.nan_to_num(past - level - trend * x[:, None, None])
            hw = w * np.minimum(1.0, 1.5 * scale / np.maximum(np.abs(r), 1e-9))
            v = np.nan_to_num(past)
            sw, sx = hw.sum(0), (hw * x[:, None, None]).sum(0)
            sxx = (hw * x[:, None, None]**2).sum(0) + (scale / trend_prior)**2
            sy, sxy = (hw * v).sum(0), (hw * v * x[:, None, None]).sum(0)
            det = np.maximum(sw * sxx - sx**2, 1e-9)
            level, trend = (sxx * sy - sx * sxy) / det, (sw * sxy - sx * sy) / det
        good = n >= min_n
        res[t] = np.where(good, y[t] - level, np.nan)
        sd[t] = np.where(good, scale, np.nan)
    return res, sd


def merge_looks(series: dict[str, list[tuple[np.ndarray, np.ndarray, np.ndarray]]]) -> dict[str, np.ndarray]:
    """``{track: [(days, residual, scale) per polarisation]}`` → one standardised score map per pass."""
    rows = []
    for name, per in series.items():
        for d in sorted({round(float(x), 3) for p in per for x in p[0]}):
            num, den = 0.0, 0.0
            for days, res, sd in per:
                k = np.flatnonzero(np.abs(days - d) < 2e-3)
                if k.size:
                    ok = np.isfinite(res[k[0]])
                    w = np.where(ok, 1.0 / np.nan_to_num(sd[k[0]], nan=1.0)**2, 0.0)
                    num, den = num + w * np.nan_to_num(res[k[0]]), den + w
            good = den > 0
            safe = np.maximum(den, 1e-9)
            rows.append((d, name, np.where(good, num / safe, np.nan), np.where(good, safe**-0.5, np.nan)))
    rows.sort(key=lambda r: r[0])
    slip, sd = np.stack([r[2] for r in rows]), np.stack([r[3] for r in rows])
    return {"day": np.array([r[0] for r in rows]), "track": np.array([r[1] for r in rows]), "slip": slip, "sd": sd,
            "z": slip / sd}

"""Slip time series: from per-date sums to one comparable score per slope and satellite pass.

The steps after :mod:`himsat.detect.slip`, all strictly causal (a date is judged only by earlier dates):

1. solve the pooled sums of every date for slip,
2. remove the error shared by the whole scene (orbit, atmosphere), which varies smoothly with height,
3. remove the patterns that many slopes share in time (:func:`shared_mode_scores`), then subtract each slope's
   own level and steady creep, predicted from its past, and scale by its past scatter,
4. merge the two polarisations of a pass.

The scores feed :class:`himsat.risk.sequential.ConformalSR`.
"""

from __future__ import annotations

import warnings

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


def remove_height_pattern(v: np.ndarray, pe: np.ndarray, pn: np.ndarray, elev: np.ndarray, satellite: np.ndarray,
                          first: int = 12) -> np.ndarray:
    """Change of ``v`` against each slope's usual value, without what depends on height and facing direction.

    Snow and melt change whole height bands and aspects at once, a failing slope changes alone. Usual = median
    of the ``first`` images of the same satellite; the pattern is fitted robustly over all slopes of a pass.
    """
    out = np.full_like(v, np.nan)
    h = (elev - np.nanmean(elev)) / 1000.0
    x = np.stack([np.ones_like(h), h, h**2, h**3, pe, pn, h * pe, h * pn], -1)
    for s in np.unique(satellite):
        i = np.flatnonzero(satellite == s)
        usual = _median(v[i[:first]])
        for t in i:
            d = v[t] - usual
            ok = np.isfinite(d)
            if ok.sum() < 50:
                continue
            a, b, w = x[ok], d[ok], np.ones(ok.sum())
            for _ in range(8):
                c = np.linalg.lstsq(a * w[:, None], b * w, rcond=None)[0]
                r = b - a @ c
                w = np.sqrt(np.minimum(1.0, 1.5 * nmad(r) / np.maximum(np.abs(r), 1e-9)))
            out[t] = d - x @ c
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


def _median(x: np.ndarray) -> np.ndarray:
    """Median over images; NaN for slopes never seen, without a warning."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return np.nanmedian(x, axis=0)


def version_breaks(y: np.ndarray, before: int = 5, after: int = 3, least: float = 1.2, factor: float = 2.5) -> list[int]:
    """Indices of the first image after each change of the archive's geocoding.

    At a change most slopes jump, each by its own amount. The jump of a slope is the median of the next
    ``after`` images minus that of the last ``before``; its spread over all slopes is compared with what is
    usual for the track. Motion of a few slopes does not change that spread.
    """
    v = y.reshape(len(y), -1)
    v = v[:, np.isfinite(v).mean(axis=0) > 0.6]
    if len(v) < before + after + 5 or v.shape[1] < 50:
        return []
    spread = np.full(len(v), np.nan)
    for i in range(before, len(v) - after + 1):
        spread[i] = nmad(_median(v[i:i + after]) - _median(v[i - before:i]))
    bar, out = max(least, factor * float(np.nanmedian(spread))), []
    for i in np.flatnonzero(spread > bar):
        lo, hi = max(0, i - before), i + before + 1
        if spread[i] == np.nanmax(spread[lo:hi]):
            out.append(int(i))
    return out


def level_breaks(y: np.ndarray, breaks: list[int], before: int = 5, after: int = 3) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Join the archive versions of a track: move everything after each break back to the level before it.

    Each slope's jump is the median of the first ``after`` images minus that of the last ``before``. Those
    first images are spent on the correction and must not be scored (second result, one flag per image).
    The correction carries its own error into every later score: the third result is the factor by which the
    noise of each image grows until the slope has a longer past in the new version.
    Slip during the first ``after`` images is lost; slip after them is kept.
    """
    out, spent, widen = y.copy(), np.zeros(len(y), bool), np.ones(len(y))
    for i in breaks:
        jump = _median(out[i:i + after]) - _median(out[max(0, i - before):i])
        out[i:] -= jump
        spent[i:i + after] = True
        widen[i + after:] = np.sqrt(1 + 1.57 * (1 / after + 1 / before))  # 1.57: a median is noisier than a mean
    return out, spent, widen


WIDEN = {"before": 5, "after": 3}


def join_versions(y: np.ndarray, match: np.ndarray, satellite: np.ndarray | None = None,
                  min_match: float = 0.5) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[int]]:
    """Bring all images of a track to one level per slope, whatever satellite or archive version they are from.

    Images of different satellites can sit metres apart on steep ground, and they may alternate from pass to
    pass. The satellite with most images is the main series: badly matched images are dropped, archive changes
    are found (:func:`version_breaks`) and levelled (:func:`level_breaks`). Every other satellite is then
    levelled to it as a whole: per slope, the median of its first 3 images minus that of the 5 main images
    nearest before them. Those 3 are not scored, and satellites with fewer than 4 images are dropped.

    ``match``: scene-median height of the correlation peak per image. Returns the levelled positions, the
    images spent on levelling, noise factors for the later ones, and the first image of every new version.
    """
    v = y.copy()
    sat = np.zeros(len(y), dtype=int) if satellite is None else np.asarray(satellite)
    names, count = np.unique(sat, return_counts=True)
    main = np.flatnonzero(sat == names[np.argmax(count)])
    v[match < min_match * np.median(match[main][:max(12, len(main) // 2)])] = np.nan
    spent, widen = np.zeros(len(v), bool), np.ones(len(v))
    breaks = [i for i in version_breaks(v[main]) if np.isfinite(v[main[i]]).any()]
    v[main], spent[main], widen[main] = level_breaks(v[main], breaks, **WIDEN)
    new = [int(main[i]) for i in breaks]
    for s in names:
        k = np.flatnonzero((sat == s) & np.isfinite(v).any(axis=(1, 2)))
        if sat[main[0]] == s:
            continue
        if len(k) < WIDEN["after"] + 1:
            v[sat == s] = np.nan
            continue
        first = k[:WIDEN["after"]]
        good = main[np.isfinite(v[main]).any(axis=(1, 2))]
        past = good[good < first[-1]]
        ref = past[-WIDEN["before"]:] if len(past) >= WIDEN["before"] else good[:WIDEN["before"]]
        v[k] -= _median(v[first]) - _median(v[ref])
        spent[first] = True
        widen[k[WIDEN["after"]:]] = np.sqrt(1 + 1.57 * (1 / WIDEN["after"] + 1 / WIDEN["before"]))
        new.append(int(first[0]))
    return v, spent, widen, sorted(new)


MIN_SLOPES_FOR_PATTERNS = 300  # in a smaller scene one moving slope is itself a "scene-wide" pattern


def shared_mode_scores(y: np.ndarray, days: np.ndarray, *, modes: int = 3, window: float = 730.0, min_n: int = 20,
                       trend_prior: float = 0.5, prior_sd: float = 0.4,
                       basis_from: np.ndarray | None = None, only: np.ndarray | None = None,
                       cache: dict | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Residual and scale of each position after removing what the whole scene does together.

    Archives change how they place pixels on the terrain (terrain model, processor). Slopes then jump by
    metres, each by its own amount but all at the same time. A failing slope moves alone. For each date the
    leading temporal patterns of all slopes over the past ``window`` days (that date included, nothing later)
    are projected out; residuals are corrected for the freedom this takes (leverage) and judged against the
    slope's own earlier residuals. A date that is a pattern of its own (first image of a new version) gives
    no score. Scenes with few slopes skip the projection. ``basis_from``: series the patterns are taken from, for injections into many slopes at once.
    ``only``: mask of slopes to score (all slopes still shape the patterns).
    ``cache``: patterns already computed from the same ``basis_from`` and settings, reused for the same set of slopes.
    """
    shp, v = y.shape[1:], y.reshape(len(y), -1)
    base = v if basis_from is None else basis_from.reshape(len(y), -1)
    res, sd = np.full(v.shape, np.nan), np.full(v.shape, np.nan)

    def fill(p: np.ndarray) -> np.ndarray:
        return np.where(np.isfinite(p), p, np.nanmedian(p, axis=0))

    for t in range(len(days)):
        k = np.flatnonzero((days <= days[t]) & (days >= days[t] - window) & (np.arange(len(days)) <= t))
        if len(k) <= min_n:
            continue
        ok = np.isfinite(v[t]) & np.isfinite(base[t]) & (np.isfinite(v[k]).mean(axis=0) >= 0.8)
        ok &= np.isfinite(base[k]).any(axis=0)
        if not ok.any():
            continue
        cols = ok if only is None else ok & only.ravel()
        if not cols.any():
            continue
        x = fill(v[np.ix_(k, cols)])
        x -= x.mean(axis=0)
        lever = np.full(len(k), 1.0 / len(k))
        if modes and ok.sum() >= MIN_SLOPES_FOR_PATTERNS:
            key = (t, ok.tobytes())
            u = None if cache is None else cache.get(key)
            if u is None:
                b = fill(base[np.ix_(k, ok)])
                b -= b.mean(axis=0)
                q = np.clip(b / (nmad(b) + 0.2), -6, 6)  # no single slope may shape a pattern
                u = np.linalg.eigh(q @ q.T)[1][:, -modes:]
                if cache is not None:
                    cache[key] = u
            x -= u @ (u.T @ x)
            lever += (u**2).sum(axis=1)
        if lever[-1] > 0.9:
            continue
        x /= np.sqrt(np.maximum(1.0 - lever, 0.1))[:, None]
        past, tau = x[:-1], ((days[k[:-1]] - days[t]) / 365.25)[:, None]
        n = len(past)
        scale = np.sqrt((n * nmad(past)**2 + 5 * prior_sd**2) / (n + 5))
        level, trend = np.median(past, axis=0), np.zeros(past.shape[1])
        for _ in range(4):  # Huber-weighted ridge regression, all slopes at once
            hw = np.minimum(1.0, 1.5 * scale / np.maximum(np.abs(past - level - trend * tau), 1e-9))
            sw, sx, sxx = hw.sum(0), (hw * tau).sum(0), (hw * tau**2).sum(0) + (scale / trend_prior)**2
            sy, sxy = (hw * past).sum(0), (hw * past * tau).sum(0)
            det = np.maximum(sw * sxx - sx**2, 1e-9)
            level, trend = (sxx * sy - sx * sxy) / det, (sw * sxy - sx * sy) / det
        res[t, cols], sd[t, cols] = x[-1] - level, scale
    return res.reshape(-1, *shp), sd.reshape(-1, *shp)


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

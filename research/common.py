"""Shared analysis code: slip sums → corrected slip series → causal scores → evidence.

Held-out data are protected: :func:`load` drops everything after the development cut-off unless the
protocol file ``research/PROTOCOL.md`` exists (it is committed before the first held-out run).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from himsat.detect import slip as S
from himsat.risk.sequential import ConformalSR

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "research"
PROTOCOL = ROOT / "research" / "PROTOCOL.md"
KEEP = ("n", "w", "r", "d", "rr", "rd", "dd", "q", "qq", "qr", "qd")
# last day (exclusive) that may be used for development; None = the whole area is held out
DEV_END = {"smoke": "2026-01-01", "lhende": "2026-01-01", "khumbu": "2026-01-01"}


def day(s: str) -> float:
    return datetime.fromisoformat(s).replace(tzinfo=UTC).timestamp() / 86400


def date(d: float) -> str:
    return datetime.fromtimestamp(d * 86400, UTC).strftime("%Y-%m-%d")


@dataclass
class Track:
    name: str
    pol: str
    day: np.ndarray
    sums: np.ndarray  # (time, sum, row, col)
    pe: np.ndarray  # cell-mean apparent shift per metre of slip
    pn: np.ndarray


@dataclass
class Area:
    name: str
    tracks: list[Track]
    elev: np.ndarray
    slope: np.ndarray
    aspect: np.ndarray
    meta: dict

    def rowcol(self, lon: float, lat: float) -> tuple[int, int]:
        from himsat.geo.grid import Grid

        g = Grid(**self.meta["grid"])
        r, c = g.lonlat_rowcol(lon, lat)
        k = int(self.meta["cell_m"] / g.res)
        return r // k, c // k


def load(name: str, heldout: bool = False) -> Area:
    d = DATA / name
    meta = json.loads((d / "meta.json").read_text())
    st = np.load(d / "static.npz")
    aspect = np.degrees(np.arctan2(st["asp_e"], st["asp_n"])) % 360
    if heldout and not PROTOCOL.exists():
        raise PermissionError("held-out data stay closed until research/PROTOCOL.md is committed")
    cut = np.inf if heldout else day(DEV_END[name])  # KeyError = area is entirely held out
    tracks = []
    for t in meta["tracks"]:
        z = np.load(d / f"R{t['orbit']:03d}_{t['pol']}.npz")
        k = z["day"] < cut
        pe, pn = S.slip_sensitivity(st["slope"], aspect, t["incidence"], S.LOOK_AZIMUTH[t["state"]])
        tracks.append(Track(f"R{t['orbit']:03d}", t["pol"], z["day"][k], z["sums"][k], pe, pn))
    return Area(name, tracks, st["elev"], st["slope"], aspect, meta)


def solve(sums: np.ndarray, size: int) -> dict[str, np.ndarray]:
    out = []
    for a in sums:
        full = np.zeros((len(S.SUM_NAMES), *a.shape[1:]))
        for i, k in enumerate(KEEP):
            full[S.SUM_NAMES.index(k)] = a[i]
        out.append(S.solve_slip(S.pool(S.SlipSums(full), size)))
    return {k: np.stack([o[k] for o in out]) for k in out[0]}


def remove_common_mode(y: np.ndarray, se: np.ndarray, tr: Track, elev: np.ndarray, order: int = 1) -> np.ndarray:
    """Subtract the error field shared by the whole scene: a shift that varies smoothly with height.

    Orbit and atmosphere errors move the image by δ(elevation). A cell reads that as slip p·δ/|p|².
    Fitted robustly over all cells of one date, so one moving slope cannot influence it.
    """
    if order < 0:
        return y.copy()
    out = y.copy()
    p2 = np.maximum(tr.pe**2 + tr.pn**2, 0.05)
    h = (elev - np.nanmean(elev)) / 1000.0
    cols = [a / p2 * h**k for k in range(order + 1) for a in (tr.pe, tr.pn)]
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


def looks(area: Area, size: int, *, order: int = 1, min_sens: float = 0.4, **kw) -> dict[str, np.ndarray]:
    """One row per acquisition: residual slip (m) and its scale, polarisations merged."""
    rows = []
    for name in sorted({t.name for t in area.tracks}):
        per = []
        for tr in (t for t in area.tracks if t.name == name):
            r = solve(tr.sums, size)
            y = remove_common_mode(r["slip"], r["se"], tr, area.elev, order)
            y[:, np.hypot(tr.pe, tr.pn) < min_sens] = np.nan  # slope cannot be seen from this track
            per.append((tr.day, *causal_residual(y, tr.day, **kw)))
        for d in sorted(set(np.round(np.concatenate([p[0] for p in per]), 4))):
            num, den = 0.0, 0.0
            for dd, res, sd in per:
                k = np.flatnonzero(np.abs(dd - d) < 1e-3)
                if k.size:
                    ok = np.isfinite(res[k[0]])
                    w = np.where(ok, 1.0 / np.nan_to_num(sd[k[0]], nan=1.0)**2, 0.0)
                    num, den = num + w * np.nan_to_num(res[k[0]]), den + w
            with np.errstate(divide="ignore", invalid="ignore"):
                rows.append((d, name, np.where(den > 0, num / den, np.nan), np.where(den > 0, den**-0.5, np.nan)))
    rows.sort(key=lambda r: r[0])
    return {"day": np.array([r[0] for r in rows]), "track": np.array([r[1] for r in rows]),
            "res": np.stack([r[2] for r in rows]), "sd": np.stack([r[3] for r in rows])}


def evidence(score: np.ndarray, **kw) -> np.ndarray:
    """Run the sequential detector over (time, row, col) scores. Returns evidence of the same shape."""
    d = ConformalSR(int(np.prod(score.shape[1:])), **kw)
    return np.stack([d.update(s.ravel()).copy() for s in score]).reshape(score.shape)

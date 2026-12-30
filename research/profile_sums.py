"""Correlation profiles along the slip direction for every slope cell and date (GPU).

Each image is matched to the mean image of one reference year. For every 64-pixel chip the correlation
surface is sampled at the shifts that s = -12 ... 12 m of downslope slip would cause in this radar geometry;
the curves of all chips in a 300 m cell are summed. Curves add up, so slope units, dates and tracks are
combined before a peak is picked, which is where single-chip matching loses weak signals.

    python research/profile_sums.py lhende --ref 2021 --until 2024-01-01
"""

from __future__ import annotations

import argparse
import json
import re
import time
from datetime import datetime

import common as C
import numpy as np
import torch
from scipy import ndimage
from slip_sums import cached_db, log

from himsat.detect import slip as S
from himsat.geo.grid import Grid
from himsat.ingest.dem import load_dem, slope_aspect

DEV = "cuda" if torch.cuda.is_available() else "cpu"
CHIP, STEP, HALF, CELL = 64, 16, 8, 30
SLIPS = np.linspace(-12, 12, 49)


def highpass(img: np.ndarray) -> torch.Tensor:
    ok = np.isfinite(img)
    a = np.where(ok, img, np.nanmean(img)).astype("float32")
    a -= ndimage.gaussian_filter(a, CHIP / 6)
    a[~ok] = 0
    return torch.tensor(a, device=DEV)


class Matcher:
    def __init__(self, grid: Grid, dem: np.ndarray, incidence: float, state: str):
        slope, aspect = slope_aspect(ndimage.gaussian_filter(dem, 2), grid.res)
        use = (slope >= 8) & (slope < 75)
        stable = (dem < np.median(dem)) & (slope > 2) & (slope < 35)
        pe, pn = S.slip_sensitivity(slope, aspect, incidence, S.LOOK_AZIMUTH[state])
        h = CHIP // 2
        self.rows, self.cols = np.arange(h, grid.height - h, STEP), np.arange(h, grid.width - h, STEP)
        ix = np.ix_(self.rows, self.cols)
        self.use, self.stable, self.pe, self.pn = use[ix], stable[ix], pe[ix], pn[ix]
        self.shape = ((grid.height + CELL - 1) // CELL, (grid.width + CELL - 1) // CELL)
        self.cell = (self.rows // CELL)[:, None] * self.shape[1] + (self.cols // CELL)[None, :]
        w = torch.hann_window(CHIP, periodic=False, device=DEV)
        self.win = w[:, None] * w[None]
        self.norm = (self.win**2).sum()

    def surfaces(self, a: torch.Tensor, b: torch.Tensor, i: np.ndarray, j: np.ndarray) -> torch.Tensor:
        h = CHIP // 2
        r, c = torch.tensor(self.rows[i] - h, device=DEV), torch.tensor(self.cols[j] - h, device=DEV)

        def chips(x):
            q = x.unfold(0, CHIP, 1).unfold(1, CHIP, 1)[r, c]
            q = q - q.mean((1, 2), keepdim=True)
            return torch.fft.rfft2(q / q.std((1, 2), keepdim=True).clamp_min(1e-6) * self.win)

        cc = torch.fft.fftshift(torch.fft.irfft2(chips(a).conj() * chips(b), s=(CHIP, CHIP)), dim=(1, 2)) / self.norm
        return cc[:, h - HALF:h + HALF + 1, h - HALF:h + HALF + 1]

    def match(self, ref: torch.Tensor, ok_ref: np.ndarray, db: np.ndarray):
        img = highpass(db)
        full = ndimage.uniform_filter((np.isfinite(db) & ok_ref).astype("float32"), CHIP)[np.ix_(self.rows, self.cols)] > 0.9
        i, j = np.nonzero(full & self.stable)
        off = []
        for k in range(0, i.size, 2048):  # co-registration from the peaks on gentle ground
            s = self.surfaces(ref, img, i[k:k + 2048], j[k:k + 2048])
            n, w = torch.arange(len(s), device=DEV), 2 * HALF + 1
            m, idx = s.reshape(len(s), -1).max(1)
            r, c = (idx // w).clamp(1, w - 2), (idx % w).clamp(1, w - 2)
            v = s[n, r, c]
            up, dn, lf, rt = s[n, r - 1, c], s[n, r + 1, c], s[n, r, c - 1], s[n, r, c + 1]
            y = r + 0.5 * (up - dn) / (up - 2 * v + dn) - HALF
            x = c + 0.5 * (lf - rt) / (lf - 2 * v + rt) - HALF
            off.append(torch.stack([y, x], 1)[m > 0.15].cpu().numpy())
        dy, dx = np.nanmedian(np.concatenate(off), 0)
        out = np.zeros((self.shape[0] * self.shape[1], len(SLIPS)))
        cnt = np.zeros(self.shape[0] * self.shape[1])
        i, j = np.nonzero(full & self.use)
        t = torch.tensor(SLIPS, device=DEV, dtype=torch.float32)
        for k in range(0, i.size, 2048):
            a, b = i[k:k + 2048], j[k:k + 2048]
            s = self.surfaces(ref, img, a, b)
            gx = (torch.tensor(self.pe[a, b], device=DEV).float()[:, None] * t / 10 + float(dx)) / HALF
            gy = (-torch.tensor(self.pn[a, b], device=DEV).float()[:, None] * t / 10 + float(dy)) / HALF
            p = torch.nn.functional.grid_sample(s[:, None].float(), torch.stack([gx, gy], -1)[:, None], mode="bicubic",
                                                align_corners=True, padding_mode="border")[:, 0, 0].cpu().numpy()
            lab = self.cell[a, b]
            np.add.at(out, lab, p)
            np.add.at(cnt, lab, 1)
        return out.reshape(*self.shape, -1).astype("float32"), cnt.reshape(self.shape).astype("float32"), (dy, dx)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--ref", type=int, required=True)
    ap.add_argument("--since", default="2020-08-01")
    ap.add_argument("--until", required=True)
    ap.add_argument("--orbits", type=int, nargs="*")
    a = ap.parse_args()
    if C.day(a.until) > C.day(C.DEV_END.get(a.name, "1900-01-01")) and not C.PROTOCOL.exists():
        raise PermissionError("held-out data stay closed until research/PROTOCOL.md is committed")
    d = C.DATA / a.name
    meta = json.loads((d / "meta.json").read_text())
    grid = Grid(**meta["grid"])
    dem = load_dem(grid)
    out = d / f"ref{a.ref}"
    out.mkdir(exist_ok=True)
    for tr in meta["tracks"]:
        if a.orbits and tr["orbit"] not in a.orbits:
            continue
        t0, files = time.time(), {}
        for p in sorted((d / "cache").glob(f"*_R{tr['orbit']:03d}_{tr['pol']}.tif")):
            t = datetime.strptime(re.search(r"_(\d{8}T\d{4})_", p.name)[1], "%Y%m%dT%H%M")
            x = (t - datetime(1970, 1, 1)).total_seconds() / 86400
            if C.day(a.since) <= x < C.day(a.until):
                files[x] = p
        dst = out / f"P{tr['orbit']:03d}_{tr['pol']}.npz"
        if dst.exists() and len(np.load(dst)["day"]) >= 0.97 * len(files):
            continue
        in_ref, b = set(), S.ReferenceBuilder(grid.shape)
        for x in sorted(files):
            if C.day(f"{a.ref}-01-01") <= x < C.day(f"{a.ref + 1}-01-01"):
                im = cached_db(files[x])
                if np.isfinite(im).mean() >= 0.3:
                    b.add(im)
                    in_ref.add(x)
        if b.count < 12:
            log(a.name, tr["orbit"], tr["pol"], "only", b.count, "reference images: skipped")
            continue

        def mean_image(q: S.ReferenceBuilder):
            ok = q.n >= max(3, 0.7 * q.count)
            return highpass(np.where(ok, q.s / np.maximum(q.n, 1), np.nan).astype("float32")), ok

        common, m, rows = mean_image(b), Matcher(grid, dem, tr["incidence"], tr["state"]), []
        for x in sorted(files):
            db = cached_db(files[x])
            if np.isfinite(db).mean() < 0.3:
                continue
            ref = mean_image(b.without(db)) if x in in_ref else common
            rows.append((x, *m.match(*ref, db)))
        np.savez(dst, day=np.array([r[0] for r in rows]), prof=np.stack([r[1] for r in rows]), n=np.stack([r[2] for r in rows]),
                 shift=np.array([r[3] for r in rows]), slips=SLIPS)
        log(a.name, tr["orbit"], tr["pol"], f"{len(rows)} dates, {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()

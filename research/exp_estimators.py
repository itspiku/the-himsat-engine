"""Which estimator measures slow slip best? Noise and response together, on development years.

Every variant is judged by the error of a 36-day slip difference divided by its *response*: real images
are warped by a known 1 m of slip (through the full radar geometry) and measured again. A method that
damps small motions therefore gains nothing from looking quiet.

    python research/exp_estimators.py lhende 19
"""

from __future__ import annotations

import json
import re
import sys
import warnings
from datetime import datetime

import common as C
import numpy as np
import pandas as pd
import rasterio
import torch
from scipy import ndimage

from himsat.detect import slip as S
from himsat.geo.grid import Grid
from himsat.ingest.dem import load_dem, slope_aspect

warnings.simplefilter("ignore")
DEV = "cuda" if torch.cuda.is_available() else "cpu"
UNIT, STEP = 90, 16


class Scene:
    """Images, terrain and geometry of one track."""

    def __init__(self, name: str, orbit: int, start: str, end: str):
        self.area = C.load(name)
        self.grid = Grid(**self.area.meta["grid"])
        self.files = {}
        for p in sorted((C.DATA / name / "cache").glob(f"*_R{orbit:03d}_VV.tif")):
            t = datetime.strptime(re.search(r"_(\d{8}T\d{4})_", p.name)[1], "%Y%m%dT%H%M")
            d = (t - datetime(1970, 1, 1)).total_seconds() / 86400
            if C.day(start) <= d < C.day(end):
                self.files[d] = p
        self.days = np.array(sorted(self.files))
        dem = load_dem(self.grid)
        self.slope, self.aspect = slope_aspect(ndimage.gaussian_filter(dem, 2), self.grid.res)
        self.watch = (dem >= 3300) & (self.slope >= 20) & (self.slope < 75)
        near = ndimage.binary_dilation(self.watch, iterations=20)  # chips must not straddle both
        self.stable = ~near & (self.slope > 3) & (self.slope < 30)
        m = next(t for t in self.area.meta["tracks"] if t["orbit"] == orbit and t["pol"] == "VV")
        self.pe, self.pn = S.slip_sensitivity(self.slope, self.aspect, m["incidence"], S.LOOK_AZIMUTH[m["state"]])
        self.db: dict[float, np.ndarray] = {}
        self.shape = (self.grid.height // UNIT, self.grid.width // UNIT)

    def image(self, d: float) -> np.ndarray:
        if d not in self.db:
            with rasterio.open(self.files[d]) as src:
                a = src.read(1)
            self.db[d] = np.where(a == -32768, np.nan, a / 20.0).astype("float16")
        return self.db[d].astype("float32")

    def warp(self, img: np.ndarray, slip: float) -> np.ndarray:
        """Move the steep slopes only: the stable ground defines zero and must stay where it is."""
        rr, cc = np.indices(img.shape, dtype="float32")
        slip = slip * ndimage.gaussian_filter(self.watch.astype("float32"), 3)
        filled = np.where(np.isfinite(img), img, np.nanmean(img))
        out = ndimage.map_coordinates(filled, [rr + self.pn * slip / 10, cc - self.pe * slip / 10], order=3, mode="nearest")
        return np.where(np.isfinite(img), out, np.nan).astype("float32")

    def season(self, d: float) -> np.ndarray:
        lag = d - self.days
        return self.days[np.any([np.abs(lag - 365.25 * y) <= 45 for y in (1, 2, 3)], axis=0)]

    def recent(self, d: float) -> np.ndarray:
        lag = d - self.days
        return self.days[(lag >= 40) & (lag <= 220)]

    def mean(self, ds: np.ndarray) -> np.ndarray:
        s = n = 0
        for d in ds:
            a = self.image(d)
            ok = np.isfinite(a)
            s, n = s + np.where(ok, a, 0), n + ok
        return np.where(n >= 0.7 * len(ds), s / np.maximum(n, 1), np.nan).astype("float32")


def highpass(img: np.ndarray, sigma: float) -> np.ndarray:
    a = np.where(np.isfinite(img), img, np.nanmean(img))
    out = a - ndimage.gaussian_filter(a, sigma)
    out[~np.isfinite(img)] = 0
    return out


def ncc(ref: np.ndarray, sec: np.ndarray, sc: Scene, chip: int, along: bool, low: float = 0.0) -> dict:
    """Chip correlation on the GPU. ``along``: also sample each correlation surface along the slip direction."""
    a, b = highpass(ref, chip / 6), highpass(sec, chip / 6)
    if low:
        a, b = ndimage.gaussian_filter(a, low), ndimage.gaussian_filter(b, low)
    h = chip // 2
    rows, cols = np.arange(h, a.shape[0] - h, STEP), np.arange(h, a.shape[1] - h, STEP)
    ok = ndimage.uniform_filter((np.isfinite(ref) & np.isfinite(sec)).astype("float32"), chip)[np.ix_(rows, cols)] > 0.9
    ok &= (sc.watch | sc.stable)[np.ix_(rows, cols)]
    li, lj = np.nonzero(ok)
    ta, tb = torch.tensor(a, device=DEV), torch.tensor(b, device=DEV)
    win = torch.hann_window(chip, periodic=False, device=DEV)
    win = win[:, None] * win[None]
    ua, ub = ta.unfold(0, chip, 1).unfold(1, chip, 1), tb.unfold(0, chip, 1).unfold(1, chip, 1)
    dx, dy, pk = (np.full(ok.shape, np.nan, "float32") for _ in range(3))
    slips = torch.linspace(-12, 12, 49, device=DEV)
    prof = np.full((*ok.shape, len(slips)), np.nan, "float32") if along else None
    pe, pn = (torch.tensor(p[np.ix_(rows, cols)][li, lj], device=DEV) for p in (sc.pe, sc.pn))
    for k in range(0, li.size, 2048):
        i, j = li[k:k + 2048], lj[k:k + 2048]
        r, c = torch.tensor(rows[i] - h, device=DEV), torch.tensor(cols[j] - h, device=DEV)
        ca, cb = ua[r, c].float(), ub[r, c].float()

        def norm(x):
            x = x - x.mean((1, 2), keepdim=True)
            return x / x.std((1, 2), keepdim=True).clamp_min(1e-6) * win

        cc = torch.fft.irfft2(torch.fft.rfft2(norm(ca)).conj() * torch.fft.rfft2(norm(cb)), s=(chip, chip))
        cc = torch.fft.fftshift(cc, dim=(1, 2)) / (win**2).sum()
        core = cc[:, h - 8:h + 9, h - 8:h + 9]
        flat = core.reshape(len(core), -1)
        m, idx = flat.max(1)
        pr, pc = (idx // 17).clamp(1, 15), (idx % 17).clamp(1, 15)
        n = torch.arange(len(core), device=DEV)
        at = lambda u, v, core=core, n=n, pr=pr, pc=pc: core[n, pr + u, pc + v]  # noqa: E731
        c0 = at(0, 0)
        orr = 0.5 * (at(-1, 0) - at(1, 0)) / (at(-1, 0) - 2 * c0 + at(1, 0))
        occ = 0.5 * (at(0, -1) - at(0, 1)) / (at(0, -1) - 2 * c0 + at(0, 1))
        good = (m > 0.15) & (orr.abs() <= 1) & (occ.abs() <= 1)
        nan = torch.tensor(float("nan"), device=DEV)
        dx[i, j] = torch.where(good, (pc + occ - 8).float(), nan).cpu()
        dy[i, j] = torch.where(good, -(pr + orr - 8).float(), nan).cpu()
        pk[i, j] = m.cpu()
        if along:  # shift by s metres of slip: columns +pe·s/10, rows −pn·s/10
            gx = pe[k:k + 2048, None] * slips / 10 / 8
            gy = -pn[k:k + 2048, None] * slips / 10 / 8
            g = torch.stack([gx, gy], -1)[:, None]
            p = torch.nn.functional.grid_sample(core[:, None].float(), g.float(), mode="bicubic", align_corners=True, padding_mode="border")
            prof[i, j] = p[:, 0, 0].cpu()
    st = sc.stable[np.ix_(rows, cols)]
    sx, sy = np.nanmedian(dx[st]), np.nanmedian(dy[st])
    return {"rows": rows, "cols": cols, "dx": dx - sx, "dy": dy - sy, "peak": pk, "prof": prof, "shift": (sx, sy), "slips": slips.cpu().numpy()}


def units(sc: Scene, rows, cols, val: np.ndarray, weight: np.ndarray | None = None) -> np.ndarray:
    """Median (or weighted mean) of node values over each slope unit."""
    lab = (rows // UNIT)[:, None] * 1000 + (cols // UNIT)[None, :]
    m = sc.watch[np.ix_(rows, cols)] & np.isfinite(val) & (rows // UNIT < sc.shape[0])[:, None] & (cols // UNIT < sc.shape[1])[None, :]
    df = pd.DataFrame({"u": lab[m], "v": val[m], "w": 1.0 if weight is None else weight[m]})
    if weight is not None:
        df["v"] *= df["w"]
    g = df.groupby("u")
    v = g["v"].median() if weight is None else g["v"].sum() / g["w"].sum().clip(lower=1e-9)
    v = v[g.size() >= 8]
    out = np.full(sc.shape, np.nan)
    out[v.index // 1000, v.index % 1000] = v.to_numpy()
    return out


def slip_from_ncc(sc: Scene, f: dict, how: str) -> np.ndarray:
    ix = np.ix_(f["rows"], f["cols"])
    pe, pn, a = sc.pe[ix], sc.pn[ix], np.radians(sc.aspect[ix])
    if how == "downslope":  # v1.0
        return units(sc, f["rows"], f["cols"], (f["dx"] * np.sin(a) + f["dy"] * np.cos(a)) * 10)
    p2 = pe**2 + pn**2
    s = (f["dx"] * pe + f["dy"] * pn) * 10 / np.maximum(p2, 0.05)
    if how == "geometry":
        return units(sc, f["rows"], f["cols"], s)
    if how == "geometry-w":  # each node weighted by how visible slip is there and how well it matched
        return units(sc, f["rows"], f["cols"], np.clip(s, -20, 20), p2 * np.nan_to_num(f["peak"])**2)
    # stack the correlation profiles of all nodes, then pick one peak per unit
    sx, sy = f["shift"]
    base = (sx * pe + sy * pn) * 10 / np.maximum(p2, 0.05)
    ok = sc.watch[ix] & np.isfinite(f["prof"][..., 0]) & (p2 > 0.1)
    ok &= (f["rows"] // UNIT < sc.shape[0])[:, None] & (f["cols"] // UNIT < sc.shape[1])[None, :]
    lab = ((f["rows"] // UNIT)[:, None] * sc.shape[1] + (f["cols"] // UNIT)[None, :])[ok]
    size = sc.shape[0] * sc.shape[1]
    n = np.bincount(lab, minlength=size)
    m = np.stack([np.bincount(lab, q, size) for q in f["prof"][ok].T], -1) / np.maximum(n, 1)[:, None]
    k = np.clip(m.argmax(1), 1, m.shape[1] - 2)
    i = np.arange(size)
    off = 0.5 * (m[i, k - 1] - m[i, k + 1]) / (m[i, k - 1] - 2 * m[i, k] + m[i, k + 1])
    v = f["slips"][k] + 0.5 * off - np.bincount(lab, base[ok], size) / np.maximum(n, 1)
    return np.where(n >= 8, v, np.nan).reshape(sc.shape)


def slip_ls(sc: Scene, ref: np.ndarray, sec: np.ndarray, robust: bool) -> np.ndarray:
    b = S.ReferenceBuilder(ref.shape)
    b.add(S.condition(ref))
    b.count = 1
    b.n[:] = np.where(np.isfinite(ref), 3, 0)  # single averaged image: uniform weights
    b.s *= 3
    b.ss *= 3
    rf = b.build(10.0)
    img = S.condition(sec)
    lab, shp = S.base_labels(ref.shape, 30)
    s0 = S.accumulate(img, rf, sc.pe, sc.pn, sc.stable, lab * 0, (1, 1))
    sh = S.solve_shift(s0)
    s = S.accumulate(img, rf, sc.pe, sc.pn, sc.watch, lab, shp)
    h, w = sc.shape
    if robust:
        v = S.solve_slip(s, sh[:2], min_pixels=300)["slip"][:h * 3, :w * 3].reshape(h, 3, w, 3).transpose(0, 2, 1, 3).reshape(h, w, 9)
        return np.where(np.isfinite(v).sum(-1) >= 5, np.nanmedian(v, -1), np.nan)
    return S.solve_slip(S.pool(s, 3), sh[:2])["slip"][1::3, 1::3][:h, :w]


def main(name: str, orbit: int) -> None:
    sc = Scene(name, orbit, "2020-08-01", "2024-01-01")  # one geocoding version (geocoding_versions.py)
    pairs = [(d, d2) for d in sc.days for d2 in sc.days if abs(d2 - d - 36) < 1 and d >= C.day("2022-01-01")]
    pairs = pairs[::3]
    print(len(pairs), "pairs", flush=True)

    def variants(ref, sec, tag):
        f = ncc(ref, sec, sc, 64, True)
        out = {f"{tag} NCC64 downslope (v1.0)": slip_from_ncc(sc, f, "downslope"), f"{tag} NCC64 geometry median": slip_from_ncc(sc, f, "geometry"),
               f"{tag} NCC64 geometry weighted": slip_from_ncc(sc, f, "geometry-w"), f"{tag} NCC64 stacked": slip_from_ncc(sc, f, "stack")}
        g = ncc(ref, sec, sc, 32, True)
        out |= {f"{tag} NCC32 geometry weighted": slip_from_ncc(sc, g, "geometry-w"), f"{tag} NCC32 stacked": slip_from_ncc(sc, g, "stack")}
        out |= {f"{tag} LS pooled": slip_ls(sc, ref, sec, False), f"{tag} LS median of 9": slip_ls(sc, ref, sec, True)}
        return out

    diffs: dict[str, list] = {}
    resp: dict[str, list] = {}
    for n, (d1, d2) in enumerate(pairs):
        im1, im2 = sc.image(d1), sc.image(d2)
        warped = sc.warp(im2, 1.0) if n % 6 == 0 else None
        for k, v in variants(im1, im2, "pair").items():
            diffs.setdefault(k, []).append(v)
        if warped is not None:
            for k, v in variants(im1, warped, "pair").items():
                resp.setdefault(k, []).append(v - diffs[k][-1])
        for tag, pick in (("season ref", sc.season), ("recent ref", sc.recent)):
            ref = sc.mean(pick(d2))  # one common reference, as a time series would use
            v1, v2 = variants(ref, im1, tag), variants(ref, im2, tag)
            for k in v2:
                diffs.setdefault(k, []).append(v2[k] - v1[k])
            if warped is not None:
                for k, v in variants(ref, warped, tag).items():
                    resp.setdefault(k, []).append(v - v2[k])
        print(n + 1, flush=True)
    rows = []
    for k, v in diffs.items():
        x = np.stack(v)
        r = np.nanmedian(np.stack(resp[k]), 0)
        ok = (np.isfinite(x).sum(0) >= 10) & np.isfinite(r)
        noise = C.nmad(x)[ok]
        eq = noise / np.maximum(np.abs(r[ok]), 0.02)
        rows.append((k, float(np.median(noise)), float(np.median(r[ok])), *np.percentile(eq, [25, 50, 75]).tolist(), int(ok.sum())))
    rows.sort(key=lambda t: t[4])
    print(f"{'variant':38} noise  response | slip-equivalent p25  p50  p75 | units")
    for t in rows:
        print(f"{t[0]:38} {t[1]:5.2f}  {t[2]:6.2f}  |  {t[3]:5.2f} {t[4]:5.2f} {t[5]:5.2f} | {t[6]}")
    (C.DATA / name / f"estimators_R{orbit:03d}.json").write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]))

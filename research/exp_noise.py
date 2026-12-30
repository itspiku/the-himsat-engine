"""Head to head on real quiet data: v1.0 offset tracking against slip tracking.

Same images, same 900 m slope units, same quantity: the error of the slip measured between two passes
36 days apart (the longest pair v1.0 uses). v1.0 reads horizontal downslope motion from the image, so
its result is divided by how strongly true slip shows up in that reading (known from the geometry).
Development years only.

    python research/exp_noise.py lhende 19
"""

from __future__ import annotations

import json
import re
import sys
import warnings
from datetime import datetime

import common as C
import numpy as np
import rasterio
from scipy import ndimage

from himsat.detect import slip as S
from himsat.detect.velocity import correct_stable_ground, downslope, offset_tracking
from himsat.geo.grid import Grid
from himsat.ingest.dem import load_dem, slope_aspect

warnings.simplefilter("ignore", RuntimeWarning)
UNIT_PX = 90


def main(name: str, orbit: int, start: str = "2022-01-01", end: str = "2024-01-01", lag: int = 36) -> None:
    area = C.load(name)
    grid = Grid(**area.meta["grid"])
    files = {}
    for p in sorted((C.DATA / name / "cache").glob(f"*_R{orbit:03d}_VV.tif")):
        t = datetime.strptime(re.search(r"_(\d{8}T\d{4})_", p.name)[1], "%Y%m%dT%H%M")
        d = (t - datetime(1970, 1, 1)).total_seconds() / 86400
        if C.day(start) <= d < C.day(end):
            files[d] = p
    days = np.array(sorted(files))

    def image(d: float) -> np.ndarray:
        with rasterio.open(files[d]) as src:
            a = src.read(1)
        return np.where(a == -32768, np.nan, a / 20.0).astype("float32")

    dem = load_dem(grid)
    slope, aspect = slope_aspect(ndimage.gaussian_filter(dem, 2), grid.res)
    stable = (dem < np.median(dem)) & (slope > 3) & (slope < 30)
    watch = (dem >= 3300) & (slope >= 20)
    tr = next(t for t in area.tracks if t.name == f"R{orbit:03d}" and t.pol == "VV")
    meta = next(t for t in area.meta["tracks"] if t["orbit"] == orbit and t["pol"] == "VV")
    pe, pn = S.slip_sensitivity(slope, aspect, meta["incidence"], S.LOOK_AZIMUTH[meta["state"]])
    a = np.radians(aspect)
    response = pe * np.sin(a) + pn * np.cos(a)  # metres that v1.0 reads per metre of true slip
    shp = (grid.height // UNIT_PX, grid.width // UNIT_PX)
    old, new, resp = [], [], None
    slip = C.solve_series(tr.sums, 3)
    y = C.remove_common_mode(slip["slip"], slip["se"], tr.pe, tr.pn, area.elev)
    centre = np.ix_(np.arange(shp[0]) * 3 + 1, np.arange(shp[1]) * 3 + 1)
    for d in days:
        d2 = days[np.abs(days - d - lag) < 1]
        i, j = np.flatnonzero(np.abs(tr.day - d) < 0.01), np.flatnonzero(np.abs(tr.day - d - lag) < 1)
        if not (d2.size and i.size and j.size):
            continue
        vf = offset_tracking(image(d), image(d2[0]), grid, lag, where=watch | stable, chip=64, step=16)
        correct_stable_ground(vf, stable)
        v = downslope(vf, aspect) * lag
        v[~watch[np.ix_(vf.rows, vf.cols)]] = np.nan
        ur, uc = vf.rows // UNIT_PX, vf.cols // UNIT_PX
        out = np.full(shp, np.nan)
        if resp is None:
            resp = np.full(shp, np.nan)
            for r in range(shp[0]):
                for c in range(shp[1]):
                    m = watch[r * UNIT_PX:(r + 1) * UNIT_PX, c * UNIT_PX:(c + 1) * UNIT_PX]
                    if m.mean() > 0.6:
                        resp[r, c] = np.median(response[r * UNIT_PX:(r + 1) * UNIT_PX, c * UNIT_PX:(c + 1) * UNIT_PX][m])
        for r in range(shp[0]):
            for c in range(shp[1]):
                q = v[np.ix_(ur == r, uc == c)]
                if np.isfinite(q).sum() >= 8:
                    out[r, c] = np.nanmedian(q)
        old.append(out)
        new.append((y[j[0]] - y[i[0]])[centre])
        print(C.date(d), len(old), flush=True)
    old, new = np.stack(old), np.stack(new)
    ok = np.isfinite(resp) & (np.isfinite(old).sum(0) >= 8) & (np.isfinite(new).sum(0) >= 8)
    with np.errstate(divide="ignore"):
        e_old, e_new = C.nmad(old)[ok] / np.maximum(np.abs(resp[ok]), 1e-3), C.nmad(new)[ok]
    res = {"area": name, "orbit": orbit, "pairs": len(old), "units": int(ok.sum()), "lag_days": lag,
           "v1_median_m": float(np.median(e_old)), "slip_median_m": float(np.median(e_new)),
           "v1_p25_p75": np.percentile(e_old, [25, 75]).tolist(), "slip_p25_p75": np.percentile(e_new, [25, 75]).tolist(),
           "ratio_median": float(np.median(e_old / e_new)), "units_improved": float((e_old > e_new).mean()),
           "v1_blind_units": float((np.abs(resp[ok]) < 0.25).mean()),
           "v1_wrong_sign_units": float((resp[ok] < 0).mean())}
    print(json.dumps(res, indent=1))
    (C.DATA / name / f"noise_R{orbit:03d}.json").write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]))

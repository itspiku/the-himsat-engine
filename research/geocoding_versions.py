"""Find geocoding discontinuities in an open RTC archive.

Every image of a track is measured against one fixed reference (the images of 2025). True slope motion is
local and slow. A change of the terrain model or processor used for geocoding instead moves many slopes at
once, abruptly, by an amount that differs from slope to slope and is the same for every image of a version.

    python research/geocoding_versions.py lhende 19
"""

from __future__ import annotations

import re
import sys
import warnings
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import common as C
import numpy as np
import rasterio
from scipy import ndimage

from himsat.detect import slip as S
from himsat.geo.grid import Grid
from himsat.ingest.dem import load_dem, slope_aspect

warnings.simplefilter("ignore", RuntimeWarning)


def main(name: str, orbit: int, pol: str = "VV") -> None:
    cut = C.day(C.DEV_END[name])
    area = C.load(name)
    grid = Grid(**area.meta["grid"])
    files = {}
    for p in sorted((C.DATA / name / "cache").glob(f"*_R{orbit:03d}_{pol}.tif")):
        t = datetime.strptime(re.search(r"_(\d{8}T\d{4})_", p.name)[1], "%Y%m%dT%H%M")
        d = (t - datetime(1970, 1, 1)).total_seconds() / 86400
        if d < cut:
            files[d] = p
    days = np.array(sorted(files))
    dem = load_dem(grid)
    slope, aspect = slope_aspect(ndimage.gaussian_filter(dem, 2), grid.res)
    m = next(t for t in area.meta["tracks"] if t["orbit"] == orbit and t["pol"] == pol)
    pe, pn = S.slip_sensitivity(slope, aspect, m["incidence"], S.LOOK_AZIMUTH[m["state"]])
    use, stable = (slope >= 8) & (slope < 75), (dem < np.median(dem)) & (slope > 2) & (slope < 35)
    lab, shp = S.base_labels(grid.shape, 30)

    def image(d: float) -> np.ndarray:
        with rasterio.open(files[d]) as src:
            a = src.read(1)
        return S.condition(np.where(a == -32768, np.nan, a / 20.0).astype("float32"))

    b = S.ReferenceBuilder(grid.shape)
    for d in days[days >= C.day("2025-01-01")]:
        b.add(image(d))
    ref = b.build(grid.res)

    def one(d: float):
        img = image(d)
        te, tn, g = S.solve_shift(S.accumulate(img, ref, pe, pn, stable, lab * 0, (1, 1)))
        s = S.accumulate(img + g * (te * ref.de + tn * ref.dn), ref, pe, pn, use, lab, shp)
        return np.stack([s[k] for k in C.KEEP]).astype("float32"), (te, tn)

    with ThreadPoolExecutor(3) as ex:
        res = list(ex.map(one, days))
    r = C.solve_series(np.stack([x[0] for x in res]), 3)
    cpe, cpn = S.slip_sensitivity(area.slope, area.aspect, m["incidence"], S.LOOK_AZIMUTH[m["state"]])
    y = C.remove_common_mode(r["slip"], r["se"], cpe, cpn, area.elev)
    np.savez_compressed(C.DATA / name / f"fixed_R{orbit:03d}_{pol}.npz", day=days, y=y.astype("float32"),
                        shift=np.array([x[1] for x in res]), platform=np.array([files[d].name[3:6] for d in days]))
    w = (area.slope >= 20)
    v = np.nanmedian(np.abs(y[:, w]), 1)
    runs, start = [], 0
    hi = v > 0.5 * (np.nanmin(v) + np.nanmax(v))
    for k in range(1, len(v) + 1):
        if k == len(v) or hi[k] != hi[start]:
            runs.append((C.date(days[start]), C.date(days[k - 1]), k - start, round(float(np.median(v[start:k])), 2), sorted({files[d].name[3:6] for d in days[start:k]})))
            start = k
    print(f"R{orbit:03d}: median |position| {np.nanmin(v):.2f} to {np.nanmax(v):.2f} m, {len(runs)} runs")
    for q in runs:
        print("  ", *q)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]))

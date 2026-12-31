"""Does the final estimator report the slip that really happened? Real images, warped by a known slip.

Patches of 900 m are moved downslope by a known amount, the
rest of the image stays, and the whole chain (matching, co-registration, stacking) measures them again.

    python research/exp_response.py lhende 64 16 19 85 121
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime

import common as C
import numpy as np
from scipy import ndimage
from slip_sums import cached_db

from himsat.detect import slip as S
from himsat.detect.profiles import CELL, ProfileMatcher, shift_curves, unit_slip
from himsat.geo.grid import Grid
from himsat.ingest.dem import load_dem, slope_aspect


def main(name: str, chip: str, step: str, *orbits: str) -> None:
    meta = json.loads((C.DATA / name / "meta.json").read_text())
    grid = Grid(**meta["grid"])
    dem = load_dem(grid)
    slope, aspect = slope_aspect(ndimage.gaussian_filter(dem, 2), grid.res)
    use, stable = (slope >= 8) & (slope < 75), (dem < np.median(dem)) & (slope > 2) & (slope < 35)
    rr, cc = np.indices(grid.shape, dtype="float32")
    out = {}
    for tr in meta["tracks"]:
        if str(tr["orbit"]) not in orbits:
            continue
        files = {}
        for p in sorted((C.DATA / name / "cache").glob(f"*_R{tr['orbit']:03d}_{tr['pol']}.tif")):
            t = datetime.strptime(re.search(r"_(\d{8})T", p.name)[1], "%Y%m%d")
            if t.year == 2023:
                files[t] = p
        ts = sorted(files)
        pe, pn = S.slip_path(slope, aspect)
        seen = S.radar_visible(slope, aspect, tr["incidence"], S.LOOK_AZIMUTH[tr["state"]])
        m, b = ProfileMatcher(grid, use & seen, stable, pe, pn, chip=int(chip), step=int(step)), S.ReferenceBuilder(grid.shape)
        for t in ts[::2]:
            b.add(cached_db(files[t]))
        ref = m.reference(b)
        n_r, n_c = m.shape
        cr, cc_ = np.arange(4, n_r - 4, 8), np.arange(4, n_c - 4, 8)
        zone = np.zeros(m.shape, bool)
        for r in cr:
            for c in cc_:
                zone[r - 1:r + 2, c - 1:c + 2] = True
        mask = ndimage.gaussian_filter(np.kron(zone, np.ones((CELL, CELL)))[:grid.height, :grid.width].astype("float32"), 2)
        ce = lambda x: x[CELL // 2::CELL, CELL // 2::CELL]  # noqa: E731
        ok = np.zeros(m.shape, bool)
        good = (ndimage.uniform_filter(dem, 90) >= 3300) & (ndimage.uniform_filter(slope, 90) >= 20) & (ndimage.uniform_filter(seen.astype("float32"), 90) >= 0.9)
        g = ce(good)
        ok[:g.shape[0], :g.shape[1]] = g
        pick = np.ix_(cr, cc_)
        for slip in (0.5, 1.0, 2.0, 4.0):
            got, inj = [], []
            for t in ts[1::6]:
                db = cached_db(files[t])
                fill = np.where(np.isfinite(db), db, np.nanmean(db))
                w = ndimage.map_coordinates(fill, [rr + pn * slip / 10 * mask, cc - pe * slip / 10 * mask], order=3, mode="nearest")
                p0, k0, _ = m.match(*ref, db)
                p1, k1, _ = m.match(*ref, np.where(np.isfinite(db), w, np.nan).astype("float32"))
                y0 = unit_slip(p0, k0)
                got.append(np.where(ok, unit_slip(p1, k1) - y0, np.nan)[pick])
                inj.append(np.where(ok, unit_slip(shift_curves(p0, slip), k0) - y0, np.nan)[pick])
            q, j = np.nanmedian(np.stack(got), 0), np.nanmedian(np.stack(inj), 0)
            q, j = q[np.isfinite(q)] / slip, j[np.isfinite(j)] / slip
            out[f"R{tr['orbit']}_{slip}"] = {"n": len(q), "warped": np.percentile(q, [25, 50, 75]).round(2).tolist(),
                                             "curve_shift": np.percentile(j, [25, 50, 75]).round(2).tolist()}
            print(name, chip, step, tr["orbit"], f"{slip} m", out[f"R{tr['orbit']}_{slip}"], flush=True)
    (C.DATA / name / f"response_{chip}_{step}.json").write_text(json.dumps(out, indent=1))
    if (name, chip, step) == ("lhende", "48", "16"):  # the settings in use
        C.save_json(out, "response")


if __name__ == "__main__":
    main(*sys.argv[1:])

"""Correlation curves (himsat.detect.profiles) of every cached image of an area against one reference year.

    python research/profile_sums.py lhende --ref 2023 --since 2022-08-01 --until 2024-01-01
"""

from __future__ import annotations

import argparse
import json
import re
import time
from datetime import datetime

import common as C
import numpy as np
from scipy import ndimage
from slip_sums import cached_db, log

from himsat.detect import slip as S
from himsat.detect.profiles import SLIPS, ProfileMatcher
from himsat.geo.grid import Grid
from himsat.ingest.dem import load_dem, slope_aspect


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--ref", type=int, required=True)
    ap.add_argument("--since", default="2020-08-01")
    ap.add_argument("--until", required=True)
    ap.add_argument("--orbits", type=int, nargs="*")
    ap.add_argument("--chip", type=int, default=48)
    ap.add_argument("--step", type=int, default=16)
    ap.add_argument("--tag", default="", help="suffix of the output folder")
    a = ap.parse_args()
    if C.day(a.until) > C.day(C.DEV_END.get(a.name, "1900-01-01")) and not C.PROTOCOL.exists():
        raise PermissionError("held-out data stay closed until research/PROTOCOL.md is committed")
    d = C.DATA / a.name
    meta = json.loads((d / "meta.json").read_text())
    grid = Grid(**meta["grid"])
    dem = load_dem(grid)
    slope, aspect = slope_aspect(ndimage.gaussian_filter(dem, 2), grid.res)
    use, stable = (slope >= 8) & (slope < 75), (dem < np.median(dem)) & (slope > 2) & (slope < 35)
    out = d / f"ref{a.ref}{a.tag}"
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
        if b.count < 10:
            log(a.name, tr["orbit"], tr["pol"], "only", b.count, "reference images: skipped")
            continue

        seen = S.radar_visible(slope, aspect, tr["incidence"], S.LOOK_AZIMUTH[tr["state"]])
        m = ProfileMatcher(grid, use & seen, stable, *S.slip_path(slope, aspect),
                           chip=a.chip, step=a.step)
        common, rows = m.reference(b), []
        for x in sorted(files):
            db = cached_db(files[x])
            if np.isfinite(db).mean() < 0.3:
                continue
            ref = m.reference(b.without(db)) if x in in_ref else common
            rows.append((x, *m.match(*ref, db)))
        np.savez(dst, day=np.array([r[0] for r in rows]), prof=np.stack([r[1] for r in rows]), n=np.stack([r[2] for r in rows]),
                 shift=np.array([r[3] for r in rows]), slips=SLIPS)
        log(a.name, tr["orbit"], tr["pol"], f"{len(rows)} dates, {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()

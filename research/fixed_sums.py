"""Slip sums of a cached archive against ONE reference: all images of a chosen year.

A moving three-year reference mixes geocoding versions of the archive (see RESEARCH_LOG, finding 2). Here
every image of a track is measured against the same reference year. To stay causal, that year must end
before the evaluated period starts. Images of the reference year are left out of their own reference.

    python research/fixed_sums.py lhende --ref 2021 --until 2024-01-01
"""

from __future__ import annotations

import argparse
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import common as C
import numpy as np
from scipy import ndimage
from slip_sums import cached_db, log

from himsat.detect import slip as S
from himsat.geo.grid import Grid
from himsat.ingest.dem import load_dem, slope_aspect


def without(b: S.ReferenceBuilder, img: np.ndarray) -> S.ReferenceBuilder:
    ok = np.isfinite(img)
    x = np.where(ok, img, 0.0)
    out = S.ReferenceBuilder(img.shape)
    out.n, out.s, out.ss, out.count = b.n - ok, b.s - x, b.ss - x * x, b.count - 1
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--ref", type=int, required=True)
    ap.add_argument("--since", default="2020-08-01")
    ap.add_argument("--until", required=True)
    ap.add_argument("--cpu", type=int, default=3)
    a = ap.parse_args()
    if C.day(a.until) > C.day(C.DEV_END.get(a.name, "1900-01-01")) and not C.PROTOCOL.exists():
        raise PermissionError("held-out data stay closed until research/PROTOCOL.md is committed")
    d = C.DATA / a.name
    meta = json.loads((d / "meta.json").read_text())
    grid = Grid(**meta["grid"])
    dem = load_dem(grid)
    slope, aspect = slope_aspect(ndimage.gaussian_filter(dem, 2), grid.res)
    use, stable = (slope >= 8) & (slope < 75), (dem < np.median(dem)) & (slope > 2) & (slope < 35)
    lab, shp = S.base_labels(grid.shape, 30)
    out = d / f"ref{a.ref}"
    out.mkdir(exist_ok=True)
    for tr in meta["tracks"]:
        t0, files = time.time(), {}
        for p in sorted((d / "cache").glob(f"*_R{tr['orbit']:03d}_{tr['pol']}.tif")):
            t = datetime.strptime(re.search(r"_(\d{8}T\d{4})_", p.name)[1], "%Y%m%dT%H%M")
            x = (t - datetime(1970, 1, 1)).total_seconds() / 86400
            if C.day(a.since) <= x < C.day(a.until):
                files[x] = p
        dst = out / f"R{tr['orbit']:03d}_{tr['pol']}.npz"
        if dst.exists() and len(np.load(dst)["day"]) >= 0.97 * len(files):
            continue
        pe, pn = S.slip_sensitivity(slope, aspect, tr["incidence"], S.LOOK_AZIMUTH[tr["state"]])
        in_ref = {x for x in files if C.day(f"{a.ref}-01-01") <= x < C.day(f"{a.ref + 1}-01-01")}
        b = S.ReferenceBuilder(grid.shape)
        for x in sorted(in_ref):
            im = cached_db(files[x])
            if np.isfinite(im).mean() >= 0.3:
                b.add(S.condition(im))
            else:
                in_ref.discard(x)
        if b.count < 12:
            log(a.name, tr["orbit"], tr["pol"], "only", b.count, "reference images: skipped")
            continue
        common = b.build(grid.res)

        def one(x: float, files=files, b=b, common=common, in_ref=in_ref, pe=pe, pn=pn):
            db = cached_db(files[x])
            if np.isfinite(db).mean() < 0.3:
                return None
            img = S.condition(db)
            ref = without(b, img).build(grid.res) if x in in_ref else common
            te, tn, g = S.solve_shift(S.accumulate(img, ref, pe, pn, stable, lab * 0, (1, 1)))
            s = S.accumulate(img + g * (te * ref.de + tn * ref.dn), ref, pe, pn, use, lab, shp)
            return x, np.stack([s[k] for k in C.KEEP]).astype("float32"), (te, tn, g)

        with ThreadPoolExecutor(a.cpu) as ex:
            res = [r for r in ex.map(one, sorted(files)) if r is not None]
        np.savez_compressed(dst, day=np.array([r[0] for r in res]), sums=np.stack([r[1] for r in res]),
                            shift=np.array([r[2] for r in res]), n_ref=b.count)
        log(a.name, tr["orbit"], tr["pol"], f"{len(res)} dates against {b.count} images of {a.ref}, {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()

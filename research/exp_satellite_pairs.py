"""Do image pairs from two satellites give false speeds in the alerting pipeline (v1.0 offset tracking)?

The production functions are run on every pair of 5 to 40 days that the pipeline would use. Scene-wide
numbers only: the spread of 1 km cell speeds across the scene, and the share of cells that pass the
pipeline's absolute limits for one pair (>= 0.05 m/day and z >= 3 with the pair's own error).

    python research/exp_satellite_pairs.py lhende 2026-03-01 2026-08-25
"""

from __future__ import annotations

import json
import re
import sys
import warnings
from collections import defaultdict
from datetime import datetime
from types import SimpleNamespace

import common as C
import numpy as np
import rasterio
from scipy import ndimage

from himsat.detect.cells import cell_stats
from himsat.detect.slip_series import nmad
from himsat.detect.velocity import correct_stable_ground, offset_tracking
from himsat.geo.grid import Grid
from himsat.ingest.dem import load_dem, slope_aspect

warnings.simplefilter("ignore")
name, t0, t1 = sys.argv[1:4]
meta = C.load(name, heldout=True, ref={"lhende": 2025, "blatten": 2024}[name], kind="P").meta
grid = Grid(**meta["grid"])
dem = load_dem(grid)
slope, aspect = slope_aspect(ndimage.gaussian_filter(dem, 2), grid.res)
watch = (dem >= C.WATCH_MIN_ELEV[name]) & (slope >= 20) & (slope < 75)
stable = ~ndimage.binary_dilation(watch, iterations=20) & (slope > 3) & (slope < 30)
tile = SimpleNamespace(core_row0=0, core_height=grid.height, core_col0=0, core_width=grid.width)
import himsat.detect.cells as cells  # noqa: E402

cells.tile_offset = lambda *_: (0, 0)  # the scene is one tile

tracks = defaultdict(list)
for p in (C.DATA / name / "cache").glob("*_VV.tif"):
    m = re.match(r"S1_(S1.)_(\d{8}T\d{4})_R(\d+)_VV", p.name)
    t = datetime.strptime(m[2], "%Y%m%dT%H%M")
    if datetime.fromisoformat(t0) <= t < datetime.fromisoformat(t1):
        tracks[m[3]].append((t, m[1], p))


def read(p):
    with rasterio.open(p) as src:
        a = src.read(1)
    return np.where(a == -32768, np.nan, a / 20.0).astype("float32")


res = defaultdict(list)
for orbit, files in sorted(tracks.items()):
    files.sort()
    img = {t: read(p) for t, _, p in files}
    for j, (tb, sb, _) in enumerate(files):
        for ta, sa, _ in [f for f in files[:j] if 5 <= (tb - f[0]).total_seconds() / 86400 <= 40][-3:]:
            dt = (tb - ta).total_seconds() / 86400
            vf = offset_tracking(img[ta], img[tb], grid, dt, where=watch | stable, chip=64, step=16, min_corr=0.1, min_snr=3.0)
            sd = correct_stable_ground(vf, stable)["stable_nmad_px"]
            used = sd is not None and sd < 1.0 and vf.valid.sum() > 20
            cs = cell_stats(vf, aspect, watch, tile, grid, sd) if used else []
            v, se = np.array([c.v for c in cs]), np.array([c.se for c in cs])
            r = {"track": orbit, "from": f"{ta:%Y-%m-%d}", "to": f"{tb:%Y-%m-%d}", "sats": f"{sa}>{sb}", "dt": round(dt),
                 "used": bool(used), "cells": len(cs)}
            if len(cs) >= 30:
                r |= {"spread_m": round(float(nmad(v) * dt), 2), "share_fast": round(float(np.mean((v >= .05) & (v / se >= 3))), 3)}
            res["same" if sa == sb else "mixed"].append(r)
out = {}
for k, x in res.items():
    good = [r for r in x if "spread_m" in r]
    out[k] = {"pairs": len(x), "rejected": sum(not r["used"] for r in x), "measured": len(good),
              "median_spread_m": round(float(np.median([r["spread_m"] for r in good])), 2) if good else None,
              "median_share_fast": round(float(np.median([r["share_fast"] for r in good])), 3) if good else None}
    print(k, out[k])
for tr in tracks:
    for k, x in res.items():
        g = [r for r in x if r["track"] == tr and "spread_m" in r]
        if g:
            print(" ", tr, k, len(g), "spread", round(float(np.median([r["spread_m"] for r in g])), 2), "m, fast cells", round(float(np.median([r["share_fast"] for r in g])), 3))
json.dump({"summary": out, "pairs": res}, open(f"research/results/satellite_pairs_{name}.json", "w", newline="\n"), indent=1)

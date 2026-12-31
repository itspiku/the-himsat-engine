"""Finding 13, next step: can one pair of images reveal that the archive moved one of them?

    python research/exp_position_states.py khumbu 2022-01-01 2026-01-01

Runs the production offset tracking on every pair the alerting pipeline would use (same satellite, same slices, up to three
earlier images 5 to 40 days before) and stores the displacement of every ~1 km² cell. ``positions_rule.py`` evaluates them.
"""

from __future__ import annotations

import json
import re
import sys
import warnings
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from types import SimpleNamespace

import common as C
import numpy as np
import rasterio
from scipy import ndimage

import himsat.detect.cells as cells
from himsat.detect.velocity import correct_stable_ground, offset_tracking
from himsat.geo.grid import Grid
from himsat.ingest.dem import load_dem, slope_aspect

warnings.simplefilter("ignore")
cells.tile_offset = lambda *_: (0, 0)  # the scene is one tile
MAX_SLICE_SHIFT_KM = 0.5


def read(p):
    with rasterio.open(p) as src:
        a = src.read(1)
    return np.where(a == -32768, np.nan, a / 20.0).astype("float32")


def main(name: str, t0: str, t1: str, workers: int = 3) -> None:
    grid = Grid(**json.loads((C.DATA / name / "meta.json").read_text())["grid"])
    dem = load_dem(grid)
    slope, aspect = slope_aspect(ndimage.gaussian_filter(dem, 2), grid.res)
    watch = (dem >= C.WATCH_MIN_ELEV[name]) & (slope >= 20) & (slope < 75)
    stable = ~ndimage.binary_dilation(watch, iterations=20) & (slope > 3) & (slope < 30)
    tile = SimpleNamespace(core_row0=0, core_height=grid.height, core_col0=0, core_width=grid.width)
    runs = json.loads((C.ROOT / "research" / "results" / "slices.json").read_text())[name]

    def cut(track, sat, day):  # position of the slices, as far as the catalogue tells
        km = [r["km"] for r in runs.get(f"R{track}", []) if r["from"] <= day and r["sat"][-2:] == sat[-2:]]
        return km[-1] if km else None

    tracks = defaultdict(list)
    for p in (C.DATA / name / "cache").glob("*_VV.tif"):
        m = re.match(r"S1_(S1.)_(\d{8}T\d{4})_R(\d+)_VV", p.name)
        t = datetime.strptime(m[2], "%Y%m%dT%H%M")
        if datetime.fromisoformat(t0) <= t < datetime.fromisoformat(t1):
            tracks[m[3]].append((t, m[1], p))
    jobs = []
    for orbit, files in sorted(tracks.items()):
        files.sort()
        for j, (tb, sb, pb) in enumerate(files):
            kb = cut(orbit, sb, f"{tb:%Y-%m-%d}")
            refs = [f for f in files[:j] if f[1] == sb and 5 <= (tb - f[0]).total_seconds() / 86400 <= 37]
            refs = [f for f in refs if None in (kb, k := cut(orbit, sb, f"{f[0]:%Y-%m-%d}")) or abs(k - kb) <= MAX_SLICE_SHIFT_KM]
            jobs += [(orbit, sb, ta, tb, pa, pb) for ta, _, pa in refs[-3:]]

    def pair(job):
        orbit, sat, ta, tb, pa, pb = job
        dt = (tb - ta).total_seconds() / 86400
        vf = offset_tracking(read(pa), read(pb), grid, dt, where=watch | stable, chip=64, step=16, min_corr=0.1, min_snr=3.0)
        sd = correct_stable_ground(vf, stable)["stable_nmad_px"]
        if sd is None or sd >= 1.0 or vf.valid.sum() <= 20:
            return None
        cs = cells.cell_stats(vf, aspect, watch, tile, grid, sd)
        return {"track": orbit, "sat": sat, "from": f"{ta:%Y-%m-%d}", "to": f"{tb:%Y-%m-%d}", "dt": round(dt), "nmad_px": float(sd),
                "cells": {c.cell: (round(c.v * dt, 3), round(c.se * dt, 3)) for c in cs}}

    with ThreadPoolExecutor(workers) as ex:
        out = []
        for k, r in enumerate(ex.map(pair, jobs), 1):
            if r is not None and len(r["cells"]) >= 30:
                out.append(r)
            if k % 25 == 0:
                print(f"{k}/{len(jobs)}", flush=True)
    path = C.DATA / name / "position_pairs.json"
    path.write_text(json.dumps(out), encoding="utf-8")
    print(name, "pairs", len(jobs), "measured", len(out))


if __name__ == "__main__":
    main(*sys.argv[1:4])

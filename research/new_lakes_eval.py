"""Protocol 4 (PROTOCOL_LAKES.md): new lakes behind blocked rivers.

    python research/new_lakes_eval.py scores AREA START END   # best score of every pass, from the local image cache
    python research/new_lakes_eval.py event NAME              # a known lake, images from the open archive
"""

from __future__ import annotations

import json
import re
import sys
import warnings
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import common as C
import numpy as np
from slip_sums import cached_db

from himsat.detect.new_lakes import NewLake, pick, possible_lakes, score
from himsat.geo.geometry import rasterize
from himsat.geo.grid import Grid, to_lonlat
from himsat.ingest.dem import load_dem
from himsat.ingest.stac import Catalog, group_acquisitions

FLOOR_DB = 2.0
LIMITS = np.arange(2.0, 12.01, 0.5)
SCORES = C.DATA / "lakes" / "v3"
MAX_AGE_DAYS, MIN_REF, MAX_REF = 60, 2, 4
EVENTS = {  # name: (box, first day, last day of the lake)
    "rasuwa": ((85.42, 28.24, 85.60, 28.38), "2026-08-26", "2026-09-10"),
    "baige1": ((98.60, 30.98, 98.80, 31.30), "2018-10-10", "2018-10-13"),
    "baige2": ((98.60, 30.98, 98.80, 31.30), "2018-11-03", "2018-11-14"),
    "sedongpu1": ((94.80, 29.62, 95.05, 29.82), "2018-10-17", "2018-10-20"),
    "sedongpu2": ((94.80, 29.62, 95.05, 29.82), "2018-10-29", "2018-11-01"),
    "hitardalur": ((-22.15, 64.72, -21.85, 64.88), "2018-07-07", "2018-09-05"),
    "hapuku": ((173.58, -42.32, 173.76, -42.17), "2016-11-13", "2017-01-12"),
    "rishiganga": ((79.62, 30.42, 79.84, 30.54), "2021-02-07", "2021-04-08"),
    "chilcotin": ((-122.98, 51.74, -122.60, 51.98), "2024-07-30", "2024-08-05"),
    "blatten": ((7.74, 46.36, 7.92, 46.47), "2025-05-28", "2025-07-27"),
    "mataian": ((121.22, 23.64, 121.38, 23.78), "2025-07-19", "2025-09-23"),
}


def ice_mask(name: str, box, grid: Grid) -> np.ndarray:
    """Mapped glaciers (OpenStreetMap), kept in the research folder after the first download."""
    from shapely.geometry import shape

    path = C.DATA / "lakes" / "glaciers" / f"{name}.json"
    if not path.exists():
        from himsat.sites.osm import fetch_glaciers

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(fetch_glaciers(tuple(box), f"lakes-{name}")))
    geoms = [shape(f["geometry"]) for f in json.loads(path.read_text())["features"]]
    return rasterize(geoms, grid) if geoms else np.zeros(grid.shape, bool)


def block_db(vv_db: np.ndarray) -> np.ndarray:
    """Average 3 × 3 pixels of 10 m in linear units; blocks with fewer than 5 valid pixels are empty."""
    h, w = (n // 3 * 3 for n in vv_db.shape)
    p = 10.0 ** (vv_db[:h, :w] / 10.0)
    p = p.reshape(h // 3, 3, w // 3, 3).swapaxes(1, 2).reshape(h // 3, w // 3, 9)
    n = np.isfinite(p).sum(-1)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(n >= 5, 10.0 * np.log10(np.nansum(p, -1) / n), np.nan).astype("float32")


def before(images: list[np.ndarray]) -> np.ndarray:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return np.nanmedian(np.stack(images), axis=0)


def run(passes: list[tuple[datetime, int, object]], load, lakes, grid: Grid, start: datetime, end: datetime) -> list[dict]:
    """All detections above the floor for every pass in the period, one row per pass."""
    todo = []
    for when, orbit, ref in passes:
        if start <= when < end:
            earlier = [p for p in passes if p[1] == orbit and timedelta(0) < when - p[0] <= timedelta(days=MAX_AGE_DAYS)][-MAX_REF:]
            todo.append((when, orbit, ref, [p[2] for p in earlier]))

    def one(t):
        when, orbit, ref, earlier = t
        row = {"time": when.isoformat(timespec="minutes"), "orbit": orbit, "references": len(earlier)}
        if len(earlier) < MIN_REF:
            return row | {"tested": False}
        now, olds = load(ref), [x for x in map(load, earlier) if x is not None]
        if now is None or len(olds) < MIN_REF:
            return row | {"tested": False}
        old = before(olds)
        s, testable = score(lakes, old, now)

        def describe(f: NewLake) -> dict:
            r, c = divmod(int(lakes.outlet[f.index]), lakes.shape[1])
            lon, lat = to_lonlat(grid.x0 + (c + 0.5) * grid.res, grid.y0 - (r + 0.5) * grid.res, grid.epsg)
            return {"lake": f.index, "db": round(f.score_db, 2), "area_m2": round(f.area_m2), "depth_m": f.depth_m,
                    "dam": [round(float(lon), 4), round(float(lat), 4)], "testable": round(f.testable, 2)}

        # "hits": overlaps resolved once, at the floor (as registered). "hits_at": resolved at each limit, as in live use
        at = {f"{x:.1f}": [describe(f) for f in pick(lakes, s, testable, x)] for x in LIMITS}
        return row | {"tested": True, "valid": round(float(np.isfinite(now).mean()), 2), "median_db": round(float(np.nanmedian(now)), 1),
                      "candidates_testable": round(float(np.isfinite(s).mean()), 2), "hits": at[f"{FLOOR_DB:.1f}"], "hits_at": at}

    with ThreadPoolExecutor(4) as ex:
        return list(ex.map(one, todo))


def area_lakes(area: str) -> tuple:
    meta = json.loads((C.DATA / area / "meta.json").read_text())
    g10 = Grid(**meta["grid"])
    grid = Grid(g10.epsg, g10.x0, g10.y0, 30.0, g10.width // 3, g10.height // 3)
    return possible_lakes(load_dem(grid, Catalog()), 30.0, ice_mask(area, meta["bbox"], grid)), grid


def scores(area: str, first: str, last: str) -> None:
    folder = C.DATA / area
    lakes, grid = area_lakes(area)
    passes = []
    for f in sorted((folder / "cache").glob("S1_*_VV.tif")):
        m = re.match(r"S1_(S1.)_(\d{8}T\d{4})_R(\d{3})_VV", f.name)
        passes.append((datetime.strptime(m[2], "%Y%m%dT%H%M"), int(m[3]), f))
    passes.sort(key=lambda p: p[0])
    seen: dict[Path, np.ndarray] = {}

    def load(f: Path) -> np.ndarray:
        if f not in seen:
            db = cached_db(f)
            if not -16 < np.nanmedian(db) < -3:  # terrain in VV; anything else is a wrong scale
                raise ValueError(f"{f.name}: median {np.nanmedian(db):.1f} dB is not plausible")
            seen[f] = block_db(db)
        return seen[f]

    rows = run(passes, load, lakes, grid, datetime.fromisoformat(first), datetime.fromisoformat(last))
    km2 = grid.width * grid.height * 0.0009
    out = {"area": area, "from": first, "to": last, "km2": round(km2, 1), "possible_lakes": len(lakes), "passes": rows}
    path = SCORES / f"scores_{area}_{first}_{last}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out))
    print(area, first, last, f"{km2:.0f} km²", len(lakes), "possible lakes;", sum(r["tested"] for r in rows), "of", len(rows), "passes tested")


def event(name: str) -> None:
    from himsat.ingest.loader import load_s1

    box, first, last = EVENTS[name]
    start, end = datetime.fromisoformat(first), datetime.fromisoformat(last) + timedelta(days=1)
    cat = Catalog()
    grid = Grid.from_lonlat_bbox(box, 30.0)
    fine = Grid(grid.epsg, grid.x0, grid.y0, 10.0, grid.width * 3, grid.height * 3)
    lakes = possible_lakes(load_dem(grid, cat), 30.0, ice_mask(name.rstrip("12"), box, grid))
    acqs = sorted(group_acquisitions(cat.search_s1(box, start - timedelta(days=MAX_AGE_DAYS), end)), key=lambda a: a.datetime)
    passes = [(a.datetime.replace(tzinfo=None), a.relative_orbit, a) for a in acqs]
    with ThreadPoolExecutor(8) as ex:
        images = dict(zip([a.key for a in acqs], ex.map(lambda a: load_s1(a, fine, cat, with_vh=False), acqs), strict=True))

    def load(a) -> np.ndarray | None:
        s = images[a.key]
        return None if s is None else block_db(s.vv_db)

    rows = run(passes, load, lakes, grid, start, end)
    out = {"event": name, "from": first, "to": last, "possible_lakes": len(lakes), "passes": rows}
    path = SCORES / f"event_{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out))
    print(name, len(lakes), "possible lakes;", sum(r["tested"] for r in rows), "of", len(rows), "passes tested")


if __name__ == "__main__":
    {"scores": scores, "event": event}[sys.argv[1]](*sys.argv[2:])

"""Turn an open Sentinel-1 RTC archive into slip sums for every slope of an area.

For each track, polarisation and date, the image is compared with the mean of same-season images from
the three previous years (never the current one), and the least-squares sums are stored on a 300 m grid.
Everything downstream (slope units, detectors, injections) works from these sums.

Causality: the reference for a date uses only images at least ~320 days older, so a slope that starts
to move is never part of its own reference.

    python research/slip_sums.py --name lhende --bbox 85.30 28.12 85.72 28.42 --out data/research
"""

from __future__ import annotations

import argparse
import json
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import Resampling
from scipy import ndimage
from shapely.geometry import shape

from himsat.detect import slip as S
from himsat.geo.grid import Grid
from himsat.ingest.dem import load_dem, slope_aspect
from himsat.ingest.loader import mosaic, read_to_grid
from himsat.ingest.stac import Catalog, group_acquisitions

KEEP = ("n", "w", "r", "d", "rr", "rd", "dd", "q", "qq", "qr", "qd")
REF_YEARS, REF_HALF_DAYS, CELL_PX = 3, 45.0, 30


def log(*a) -> None:
    print(f"[{time.strftime('%H:%M:%S')}]", *a, flush=True)


def search(bbox, start: int, end: int, cat: Catalog):
    acqs, geoms = [], {}
    for y in range(start, end + 1):
        lo, hi = datetime(y, 1, 1, tzinfo=UTC), datetime(y, 12, 31, 23, 59, tzinfo=UTC)
        for i in cat._search("S1", bbox, lo, hi):
            geoms[i.id] = i.geometry
        acqs += group_acquisitions(cat.search_s1(bbox, lo, hi))
    return acqs, geoms


def cached_db(path: Path) -> np.ndarray:
    with rasterio.open(path) as src:
        a = src.read(1)
    return np.where(a == -32768, np.nan, a / 20.0).astype("float32")


def write_db(path: Path, db: np.ndarray, grid: Grid) -> None:
    """Cache as int16 in steps of 0.05 dB (speckle is above 1 dB, so nothing is lost)."""
    q = np.where(np.isfinite(db), np.round(np.nan_to_num(db) * 20), -32768).astype("int16")
    tmp = path.with_suffix(".part.tif")
    with rasterio.open(tmp, "w", driver="GTiff", width=grid.width, height=grid.height, count=1, dtype="int16",
                       crs=f"EPSG:{grid.epsg}", transform=grid.transform, nodata=-32768, compress="deflate",
                       predictor=2, tiled=True) as dst:
        dst.write(q, 1)
    tmp.replace(path)


def fetch(acq, pol: str, grid: Grid, cat: Catalog, cache: Path) -> bool:
    """Download one image into the cache, without keeping it in memory."""
    path = cache / f"{acq.key}_{pol}.tif"
    if path.exists():
        return True
    try:
        hrefs = [i.assets[pol] for i in acq.items if pol in i.assets]
        if not hrefs:
            return False
        lin = mosaic([read_to_grid(h, grid, resampling=Resampling.nearest, catalog=cat, cache=False) for h in hrefs])
        with np.errstate(divide="ignore", invalid="ignore"):
            db = 10 * np.log10(lin)
        db[~np.isfinite(db)] = np.nan
        write_db(path, db, grid)
        return True
    except Exception as e:
        log("skip", acq.key, pol, str(e)[:120])
        return False


def load_track(acqs, pol: str, grid: Grid, cat: Catalog, workers: int, cache: Path) -> tuple[list, list]:
    def one(acq):
        path = cache / f"{acq.key}_{pol}.tif"
        try:
            if path.exists():
                db = cached_db(path)
                return S.condition(db).astype("float16") if np.isfinite(db).mean() >= 0.3 else None
            hrefs = [i.assets[pol] for i in acq.items if pol in i.assets]
            if not hrefs:
                return None
            lin = mosaic([read_to_grid(h, grid, resampling=Resampling.nearest, catalog=cat, cache=False) for h in hrefs])
            with np.errstate(divide="ignore", invalid="ignore"):
                db = 10 * np.log10(lin)
            db[~np.isfinite(db)] = np.nan
            write_db(path, db, grid)
            if np.isfinite(db).mean() < 0.3:
                return None
            return S.condition(db).astype("float16")
        except Exception as e:
            log("skip", acq.key, pol, str(e)[:120])
            return None

    with ThreadPoolExecutor(workers) as ex:
        imgs = list(ex.map(one, acqs))
    ok = [k for k, im in enumerate(imgs) if im is not None]
    return [acqs[k] for k in ok], [imgs[k] for k in ok]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--bbox", nargs=4, type=float, required=True)
    ap.add_argument("--start", type=int, default=2017)
    ap.add_argument("--end", type=int, default=2026)
    ap.add_argument("--out", default="data/research")
    ap.add_argument("--pols", nargs="+", default=["VV", "VH"])
    ap.add_argument("--io", type=int, default=12)
    ap.add_argument("--cpu", type=int, default=4)
    ap.add_argument("--max-scenes", type=int, default=0, help="newest N per track (smoke test)")
    ap.add_argument("--cache-only", action="store_true", help="only download; fixed_sums.py does the sums")
    a = ap.parse_args()
    grid = Grid.from_lonlat_bbox(tuple(a.bbox), 10.0)
    out = Path(a.out) / a.name
    cache = out / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    cat = Catalog()
    dem = load_dem(grid, cat)
    slope, aspect = slope_aspect(ndimage.gaussian_filter(dem, 2), grid.res)
    labels, shp = S.base_labels(grid.shape, CELL_PX)
    cnt = np.maximum(np.bincount(labels.ravel(), minlength=shp[0] * shp[1]).reshape(shp), 1)

    def cell_mean(x):
        return (np.bincount(labels.ravel(), x.ravel().astype("float64"), shp[0] * shp[1]).reshape(shp) / cnt).astype("float32")

    asp = np.radians(aspect)
    static = {"elev": cell_mean(dem), "slope": cell_mean(slope), "asp_e": cell_mean(np.sin(asp)), "asp_n": cell_mean(np.cos(asp))}
    use = (slope >= 8) & (slope < 75)
    # co-registration reference: gentle ground in the lower half of the area, away from most ice
    stable = (dem < np.median(dem)) & (slope > 2) & (slope < 35)
    one_cell = np.zeros(grid.shape, dtype=int)
    acqs, geoms = search(a.bbox, a.start, a.end, cat)
    tracks = defaultdict(list)
    for q in acqs:
        tracks[(q.relative_orbit, q.orbit_state)].append(q)
    log(a.name, grid.shape, "cells", shp, {k[0]: len(v) for k, v in tracks.items()})
    lon, lat = (a.bbox[0] + a.bbox[2]) / 2, (a.bbox[1] + a.bbox[3]) / 2
    meta = {"bbox": a.bbox, "cell_m": CELL_PX * grid.res, "shape": shp, "keep": KEEP,
            "grid": {k: getattr(grid, k) for k in ("epsg", "x0", "y0", "res", "width", "height")}, "tracks": []}
    np.savez_compressed(out / "static.npz", **static)
    for (orbit, state), qs in sorted(tracks.items(), key=lambda t: t[0][0] or 0):
        qs = sorted(qs, key=lambda q: q.datetime)[-a.max_scenes:]
        if len(qs) < 40 and not a.max_scenes:
            continue
        lk = S.LOOK_AZIMUTH[state]
        incs = [S.incidence_at(shape(geoms[i.id]), lon, lat, lk) for q in qs[-30:] for i in q.items if i.id in geoms]
        incs = [v for v in incs if v]
        inc = float(np.median(incs)) if incs else 39.0
        pe, pn = S.slip_sensitivity(slope, aspect, inc, lk)
        sens = cell_mean(np.hypot(pe, pn))
        for pol in a.pols:
            t0 = time.time()
            if a.cache_only:
                with ThreadPoolExecutor(a.io) as ex:
                    n = sum(ex.map(lambda q, pol=pol: fetch(q, pol, grid, cat, cache), qs))
                meta["tracks"].append({"orbit": orbit, "state": state, "pol": pol, "incidence": inc, "dates": n})
                log(f"track {orbit} {pol} inc {inc:.1f}: {n} images cached in {time.time() - t0:.0f}s")
                continue
            kept, imgs = load_track(qs, pol, grid, cat, a.io, cache)
            log(f"track {orbit} {pol} inc {inc:.1f}: {len(imgs)} images in {time.time() - t0:.0f}s")
            days = np.array([q.datetime.timestamp() / 86400 for q in kept])

            def run(k: int, kept=kept, imgs=imgs, days=days, pe=pe, pn=pn):
                lag = days[k] - days
                ref_k = [j for j in range(len(days)) if any(abs(lag[j] - 365.25 * y) <= REF_HALF_DAYS for y in range(1, REF_YEARS + 1))]
                if len(ref_k) < 8:
                    return None
                b = S.ReferenceBuilder(grid.shape)
                for j in ref_k:
                    b.add(imgs[j].astype("float32"))
                ref = b.build(grid.res)
                img = imgs[k].astype("float32")
                te, tn, g = S.solve_shift(S.accumulate(img, ref, pe, pn, stable, one_cell, (1, 1)))
                img = img + g * (te * ref.de + tn * ref.dn)
                s = S.accumulate(img, ref, pe, pn, use, labels, shp)
                return k, len(ref_k), te, tn, g, np.stack([s[x] for x in KEEP]).astype("float32")

            with ThreadPoolExecutor(a.cpu) as ex:
                res = [r for r in ex.map(run, range(len(kept))) if r is not None]
            if not res:
                log("  no date has enough reference images")
                continue
            ks = [r[0] for r in res]
            np.savez_compressed(out / f"R{orbit:03d}_{pol}.npz", sums=np.stack([r[5] for r in res]), sens=sens,
                                time=np.array([kept[k].datetime.isoformat() for k in ks]), day=days[ks],
                                platform=np.array([kept[k].platform for k in ks]), n_ref=np.array([r[1] for r in res]),
                                shift=np.array([r[2:5] for r in res]))
            meta["tracks"].append({"orbit": orbit, "state": state, "pol": pol, "incidence": inc, "dates": len(ks)})
            log(f"  {len(ks)} dates summed, {time.time() - t0:.0f}s total")
            (out / "meta.json").write_text(json.dumps(meta, indent=1))
    (out / "meta.json").write_text(json.dumps(meta, indent=1))
    log("DONE", a.name)


if __name__ == "__main__":
    main()

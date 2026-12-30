"""Build a co-registered Sentinel-1 RTC (VV) stack for one area, from open data only.

Every acquisition is written once as a compressed int16 GeoTIFF (gamma0 in 0.01 dB) on the common
UTM grid. RTC pixels already sit on that grid, so nearest-neighbour reading keeps the original
samples: no interpolation, hence no sub-pixel bias added before offset tracking.

    python research/build_stack.py --name lhende --bbox 85.30 28.12 85.72 28.42 --start 2022-01-01
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import Resampling

from himsat.geo.grid import Grid
from himsat.ingest.loader import mosaic, read_to_grid
from himsat.ingest.stac import Catalog, group_acquisitions

NODATA = -32768


def fetch(acq, grid: Grid, out: Path, cat: Catalog) -> dict:
    meta = {"key": acq.key, "time": acq.datetime.isoformat(), "orbit": acq.relative_orbit,
            "state": acq.orbit_state, "platform": acq.platform}
    path = out / f"{acq.key}.tif"
    if not path.exists():
        parts = [read_to_grid(i.assets["VV"], grid, resampling=Resampling.nearest, catalog=cat, cache=False)
                 for i in acq.items]
        lin = mosaic(parts)
        with np.errstate(divide="ignore", invalid="ignore"):
            db = 1000.0 * np.log10(lin)
        arr = np.where(np.isfinite(db), np.clip(np.round(db), -32000, 32000), NODATA).astype("int16")
        tmp = path.with_suffix(".part.tif")
        with rasterio.open(tmp, "w", driver="GTiff", width=grid.width, height=grid.height, count=1, dtype="int16",
                           crs=f"EPSG:{grid.epsg}", transform=grid.transform, nodata=NODATA, compress="deflate",
                           predictor=2, tiled=True) as dst:
            dst.write(arr, 1)
        tmp.replace(path)
    with rasterio.open(path) as src:
        meta["valid"] = float((src.read(1, out_shape=(src.height // 16, src.width // 16)) != NODATA).mean())
    return meta


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--bbox", nargs=4, type=float, required=True)
    ap.add_argument("--start", default="2022-01-01")
    ap.add_argument("--end", default="2026-12-31")
    ap.add_argument("--out", default="data/research")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    grid = Grid.from_lonlat_bbox(tuple(a.bbox), 10.0)
    out = Path(a.out) / a.name / "s1"
    out.mkdir(parents=True, exist_ok=True)
    cat = Catalog()
    acqs, year0 = [], int(a.start[:4])
    for y in range(year0, int(a.end[:4]) + 1):  # yearly queries stay below the catalogue's item cap
        s = max(datetime.fromisoformat(a.start), datetime(y, 1, 1)).replace(tzinfo=UTC)
        e = min(datetime.fromisoformat(a.end), datetime(y, 12, 31, 23, 59)).replace(tzinfo=UTC)
        acqs += group_acquisitions(cat.search_s1(a.bbox, s, e))
    if a.limit:
        acqs = acqs[-a.limit:]
    print(f"{a.name}: {len(acqs)} acquisitions, grid {grid.width}x{grid.height} EPSG:{grid.epsg}", flush=True)
    metas = []
    with ThreadPoolExecutor(a.workers) as ex:
        futs = {ex.submit(fetch, q, grid, out, cat): q for q in acqs}
        for n, f in enumerate(as_completed(futs), 1):
            try:
                metas.append(f.result())
            except Exception as e:  # recorded, and retried on the next run
                print(f"FAILED {futs[f].key}: {str(e)[:160]}", flush=True)
            if n % 25 == 0:
                print(f"{n}/{len(acqs)}", flush=True)
    metas.sort(key=lambda m: m["time"])
    g = {k: getattr(grid, k) for k in ("epsg", "x0", "y0", "res", "width", "height")}
    (out.parent / "stack.json").write_text(json.dumps({"bbox": a.bbox, "grid": g, "scenes": metas}, indent=1))
    print(f"DONE {len(metas)}/{len(acqs)}", flush=True)


if __name__ == "__main__":
    main()

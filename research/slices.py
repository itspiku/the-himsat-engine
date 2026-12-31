"""Do the jumps of the archive follow the satellite or the way the orbit is cut into slices?

Users of the archive traced such jumps to slice boundaries (github.com/microsoft/PlanetaryComputer issues 492
and 519). Here the position of the slice that covers the area centre is read from the catalogue for every
pass, and compared with (1) the jumps found from the images and (2) the false motion of every image pair
measured by ``exp_satellite_pairs.py``.

    python research/slices.py        # reads the catalogue only, no images
"""

import json
from collections import defaultdict
from datetime import datetime

import common as C
import numpy as np
from scipy.stats import spearmanr
from shapely.geometry import Point, shape

from himsat.ingest.stac import Catalog

AREAS = {"lhende": ("2019-06-01", "2026-12-30"), "khumbu": ("2022-01-01", "2025-12-31"), "chamoli": ("2018-01-01", "2021-02-10"),
         "blatten": ("2022-08-01", "2025-05-29"), "scerscen": ("2022-08-01", "2024-04-15"), "brienz": ("2022-08-01", "2023-06-16")}


def positions(name: str, a: str, b: str) -> dict:
    """``{track: [(date, satellite, latitude of the slice centre in km)]}``."""
    w, s, e, n = json.loads((C.DATA / name / "meta.json").read_text())["bbox"]
    mid, cat, items = Point((w + e) / 2, (s + n) / 2), Catalog(), {}
    for y in range(int(a[:4]), int(b[:4]) + 1):  # yearly queries stay below the item cap
        for it in cat.search_s1((w, s, e, n), max(datetime.fromisoformat(a), datetime(y, 1, 1)),
                                min(datetime.fromisoformat(b), datetime(y + 1, 1, 1))):
            items[it.id] = it
    out = defaultdict(dict)
    for i in items.values():
        g = shape(i.properties["_footprint"])
        if g.contains(mid):
            out[f"R{i.relative_orbit:03d}"][f"{i.datetime:%Y-%m-%d}"] = (i.platform[-3:].upper(), round(g.centroid.y * 111.2, 1))
    return {t: [(d, *v) for d, v in sorted(p.items())] for t, p in sorted(out.items())}


def main() -> None:
    res = {}
    for name, (a, b) in AREAS.items():
        pos = positions(name, a, b)
        res[name] = {}
        for t, rows in pos.items():
            runs = []
            for d, sat, y in rows:
                if runs and abs(y - runs[-1]["km"]) <= 5 and sat == runs[-1]["sat"]:
                    runs[-1]["images"] += 1
                else:
                    runs.append({"from": d, "sat": sat, "km": y, "images": 1})
            ref = runs[0]["km"]
            for r in runs:
                r["km"] = round(r["km"] - ref, 1)
            res[name][t] = runs
            print(name, t, " | ".join(f"{r['from']} {r['sat']} {r['km']:+.0f} km x{r['images']}" for r in runs[-14:]), flush=True)
        f = C.ROOT / "research" / "results" / f"satellite_pairs_{name}.json"
        if f.exists():
            x = []
            for kind, pairs in json.loads(f.read_text())["pairs"].items():
                for p in pairs:
                    at = {d: y for d, _, y in pos[f"R{p['track']}"]}
                    if "spread_m" in p and p["from"] in at and p["to"] in at:
                        x.append((abs(at[p["to"]] - at[p["from"]]), kind, p["spread_m"], p["track"]))
            print("  pairs:", len(x), "rank correlation of slice offset and false motion", np.round(spearmanr([i[0] for i in x], [i[2] for i in x]), 4))
            table = {}
            for kind in ("same", "mixed"):
                for lo, hi in ((0, 5), (5, 30), (30, 90), (90, 999)):
                    v = [i[2] for i in x if i[1] == kind and lo <= i[0] < hi]
                    if v:
                        table[f"{kind} satellite, slices {lo}-{hi} km apart"] = {"pairs": len(v), "median_spread_m": round(float(np.median(v)), 2),
                                                                                  "range": [min(v), max(v)]}
                        print("   ", kind, f"{lo}-{hi} km", table[f"{kind} satellite, slices {lo}-{hi} km apart"], sorted({i[3] for i in x if i[1] == kind and lo <= i[0] < hi}))
            res[name]["pairs"] = table
    C.save_json(res, "slices")


if __name__ == "__main__":
    main()

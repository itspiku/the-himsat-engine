"""Protocol 4: choose the limit on quiet years, then judge the quiet test years and the known lakes.

    python research/new_lakes_rule.py choose
    python research/new_lakes_rule.py test --events data/research/kaggle/himsat-lake-events/lakes
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path

import common as C
import numpy as np
from new_lakes_eval import EVENTS

from himsat.detect.new_lakes import possible_lakes
from himsat.geo.grid import Grid
from himsat.ingest.dem import load_dem
from himsat.ingest.stac import Catalog

CHOOSE = {"khumbu": range(2022, 2026), "lhende": range(2022, 2025), "blatten": range(2022, 2025), "scerscen": range(2022, 2024),
          "brienz": range(2022, 2023), "chamoli": range(2019, 2021)}
TEST = {"khumbu": (2020, 2021, 2026), "lhende": (2019, 2020, 2021, 2026), "blatten": (2020, 2021), "scerscen": (2020, 2021),
        "brienz": (2020, 2021), "chamoli": (2018,)}
LIMITS = np.arange(2.0, 12.01, 0.5)
MAX_PER_1000KM2_YEAR = {"choose": 1.0, "test": 2.0}
SAME_REPORT_DAYS = 60
PLACES = {"baige1": (98.704722, 31.082336, 10), "baige2": (98.704722, 31.082336, 10), "sedongpu1": (94.938, 29.748, 3),
          "sedongpu2": (94.938, 29.748, 3), "hitardalur": (-22.0, 64.8, 10), "hapuku": (173.664, -42.237, 3),
          "rishiganga": (79.73, 30.47, 10), "chilcotin": (-122.78, 51.86, 10), "blatten": (7.82, 46.41, 3), "mataian": (121.299, 23.715, 3)}
BLOCKED = {k: v[1] for k, v in EVENTS.items()}


def period(area: str, year: int) -> tuple[str, str]:
    end = "2026-08-26" if (area, year) == ("lhende", 2026) else "2026-12-31" if year == 2026 else f"{year + 1}-01-01"
    return f"{year}-01-01", end


def area_reports(area: str, years, limit: float) -> tuple[list[dict], float]:
    """Reports of an area at this limit, and the time and ground watched (1,000 km² years)."""
    files = [json.loads((C.DATA / "lakes" / "scores_{}_{}_{}.json".format(area, *period(area, y))).read_text()) for y in years]
    g10 = Grid(**json.loads((C.DATA / area / "meta.json").read_text())["grid"])
    grid = Grid(g10.epsg, g10.x0, g10.y0, 30.0, g10.width // 3, g10.height // 3)
    lakes = None
    last = np.full(grid.shape, -10_000.0).ravel()
    out, exposure = [], 0.0
    for d in files:
        days = [datetime.fromisoformat(p["time"]) for p in d["passes"]]
        exposure += d["km2"] / 1000 * ((max(days) - min(days)).days + 1) / 365.25
        for p in d["passes"]:
            t = datetime.fromisoformat(p["time"]).timestamp() / 86400
            for h in p.get("hits", []):
                if h["db"] < limit:
                    continue
                lakes = lakes or possible_lakes(load_dem(grid, Catalog()), 30.0)
                cells = lakes.of(h["lake"])
                if t - last[cells].max() > SAME_REPORT_DAYS:
                    out.append({"area": area, "time": p["time"], "orbit": p["orbit"], **h})
                last[cells] = t
    return out, exposure


def quiet(which: dict, limit: float) -> dict:
    rows, exposure = [], 0.0
    per_area = {}
    for area, years in which.items():
        r, e = area_reports(area, years, limit)
        rows += r
        exposure += e
        per_area[area] = {"reports": len(r), "thousand_km2_years": round(e, 2)}
    return {"limit_db": float(limit), "reports": len(rows), "thousand_km2_years": round(exposure, 2),
            "per_1000km2_year": round(len(rows) / exposure, 2), "areas": per_area, "list": rows}


def km(lon: float, lat: float, lon2: float, lat2: float) -> float:
    return float(np.hypot((lon - lon2) * np.cos(np.radians(lat2)), lat - lat2) * 111.2)


def judge(name: str, d: dict, limit: float) -> dict:
    lon, lat, radius = PLACES[name]
    blocked = datetime.fromisoformat(BLOCKED[name])
    tested = [p for p in d["passes"] if p["tested"]]
    hits = [(p, h) for p in tested for h in p["hits"] if h["db"] >= limit and km(*h["dam"], lon, lat) <= radius]
    best = max((h["db"] for p in tested for h in p["hits"] if km(*h["dam"], lon, lat) <= radius), default=None)
    out = {"passes": len(d["passes"]), "tested": len(tested), "first_tested": tested[0]["time"] if tested else None,
           "found": bool(hits), "best_db_near": best,
           "elsewhere": sum(h["db"] >= limit and km(*h["dam"], lon, lat) > radius for p in tested for h in p["hits"])}
    if hits:
        p, h = max(((p, h) for p, h in hits if p["time"] == hits[0][0]["time"]), key=lambda x: x[1]["area_m2"])
        out |= {"first_report": p["time"], "delay_days": round((datetime.fromisoformat(p["time"]) - blocked) / timedelta(days=1), 1), "report": h}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["choose", "test"])
    ap.add_argument("--events", type=Path)
    a = ap.parse_args()
    path = C.ROOT / "research" / "results" / "new_lakes_rule.json"
    if a.step == "choose":
        table = [quiet(CHOOSE, x) for x in LIMITS]
        good = [t for t in table if t["per_1000km2_year"] <= MAX_PER_1000KM2_YEAR["choose"]]
        out = {"limit_db": good[0]["limit_db"] if good else None, "chosen": good[0] if good else None,
               "table": [{k: t[k] for k in ("limit_db", "reports", "per_1000km2_year")} for t in table]}
    else:
        out = json.loads(path.read_text())
        limit = out["limit_db"]
        out["quiet_test"] = quiet(TEST, limit)
        out["known_lakes"] = {n: judge(n, json.loads((a.events / f"event_{n}.json").read_text()), limit) for n in PLACES}
        seen = [v for v in out["known_lakes"].values() if v["tested"]]
        found = sum(v["found"] for v in seen)
        ok = 2 * found >= len(seen) and out["quiet_test"]["per_1000km2_year"] <= MAX_PER_1000KM2_YEAR["test"]
        out |= {"lakes_with_a_testable_pass": len(seen), "found": found, "verdict": "adopted" if ok else "failed"}
    C.save_json(out, "new_lakes_rule")
    print(json.dumps({k: v for k, v in out.items() if k not in ("chosen", "quiet_test")}, indent=1))
    for k in ("chosen", "quiet_test"):
        if out.get(k):
            print(k, {x: y for x, y in out[k].items() if x != "list"})


if __name__ == "__main__":
    main()

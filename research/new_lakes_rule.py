"""Protocol 4: choose the limit on quiet years, then judge the quiet test years and the known lakes.

    python research/new_lakes_rule.py choose
    python research/new_lakes_rule.py test --events data/research/kaggle/himsat-lake-events-v2/lakes
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

import common as C
import numpy as np
from new_lakes_eval import EVENTS, LIMITS, SCORES, area_lakes

CHOOSE = {"khumbu": range(2022, 2026), "lhende": range(2022, 2025), "blatten": range(2022, 2025), "scerscen": range(2022, 2024),
          "brienz": range(2022, 2023), "chamoli": range(2019, 2021)}
TEST = {"khumbu": (2020, 2021, 2026), "lhende": (2019, 2020, 2021, 2026), "blatten": (2020, 2021), "scerscen": (2020, 2021),
        "brienz": (2020, 2021), "chamoli": (2018,)}
shapes = lru_cache(area_lakes)
MAX_PER_1000KM2_YEAR = {"choose": 1.0, "test": 2.0}
SAME_REPORT_DAYS = 60
PLACES = {"baige1": (98.704722, 31.082336, 10), "baige2": (98.704722, 31.082336, 10), "sedongpu1": (94.938, 29.748, 3),
          "sedongpu2": (94.938, 29.748, 3), "hitardalur": (-22.0, 64.8, 10), "hapuku": (173.664, -42.237, 3),
          "rishiganga": (79.73, 30.47, 10), "chilcotin": (-122.78, 51.86, 10), "blatten": (7.82, 46.41, 3), "mataian": (121.299, 23.715, 3)}
BLOCKED = {k: v[1] for k, v in EVENTS.items()}


def period(area: str, year: int) -> tuple[str, str]:
    end = "2026-08-26" if (area, year) == ("lhende", 2026) else "2026-12-31" if year == 2026 else f"{year + 1}-01-01"
    return f"{year}-01-01", end


def hits(p: dict, limit: float, live: bool) -> list[dict]:
    """Detections of a pass at this limit. ``live``: overlaps resolved at the limit itself, not at 2 dB (amendment 2)."""
    found = p.get("hits_at", {}).get(f"{limit:.1f}", []) if live else p.get("hits", [])
    return [h for h in found if h["db"] >= limit]


def area_reports(area: str, years, limit: float, live: bool) -> tuple[list[dict], float]:
    """Reports of an area at this limit, and the time and ground watched (1,000 km² years)."""
    files = [json.loads((SCORES / "scores_{}_{}_{}.json".format(area, *period(area, y))).read_text()) for y in years]
    lakes, last = None, None
    out, exposure = [], 0.0
    for d in files:
        days = [datetime.fromisoformat(p["time"]) for p in d["passes"]]
        exposure += d["km2"] / 1000 * ((max(days) - min(days)).days + 1) / 365.25
        for p in d["passes"]:
            t = datetime.fromisoformat(p["time"]).timestamp() / 86400
            for h in hits(p, limit, live):
                if lakes is None:
                    lakes = shapes(area)[0]
                    last = np.full(int(np.prod(lakes.shape)), -10_000.0)
                cells = lakes.of(h["lake"])
                if t - last[cells].max() > SAME_REPORT_DAYS:
                    out.append({"area": area, "time": p["time"], "orbit": p["orbit"], **h})
                last[cells] = t
    return out, exposure


def quiet(which: dict, limit: float, live: bool) -> dict:
    rows, exposure = [], 0.0
    per_area = {}
    for area, years in which.items():
        r, e = area_reports(area, years, limit, live)
        rows += r
        exposure += e
        per_area[area] = {"reports": len(r), "thousand_km2_years": round(e, 2)}
    return {"limit_db": float(limit), "reports": len(rows), "thousand_km2_years": round(exposure, 2),
            "per_1000km2_year": round(len(rows) / exposure, 2), "areas": per_area, "list": rows}


def km(lon: float, lat: float, lon2: float, lat2: float) -> float:
    return float(np.hypot((lon - lon2) * np.cos(np.radians(lat2)), lat - lat2) * 111.2)


def judge(name: str, d: dict, limit: float, live: bool) -> dict:
    lon, lat, radius = PLACES[name]
    blocked = datetime.fromisoformat(BLOCKED[name])
    tested = [p for p in d["passes"] if p["tested"]]
    near = [(p, h) for p in tested for h in hits(p, limit, live) if km(*h["dam"], lon, lat) <= radius]
    best = max((h["db"] for p in tested for h in p["hits"] if km(*h["dam"], lon, lat) <= radius), default=None)
    out = {"passes": len(d["passes"]), "tested": len(tested), "first_tested": tested[0]["time"] if tested else None,
           "found": bool(near), "best_db_near": best,
           "elsewhere": sum(km(*h["dam"], lon, lat) > radius for p in tested for h in hits(p, limit, live))}
    if near:
        p, h = max(((p, h) for p, h in near if p["time"] == near[0][0]["time"]), key=lambda x: x[1]["area_m2"])
        out |= {"first_report": p["time"], "delay_days": round((datetime.fromisoformat(p["time"]) - blocked) / timedelta(days=1), 1), "report": h}
    return out


def choose(live: bool) -> dict:
    table = [quiet(CHOOSE, x, live) for x in LIMITS]
    good = [t for t in table if t["per_1000km2_year"] <= MAX_PER_1000KM2_YEAR["choose"]]
    return {"limit_db": good[0]["limit_db"] if good else None, "chosen": good[0] if good else None,
            "table": [{k: t[k] for k in ("limit_db", "reports", "per_1000km2_year")} for t in table]}


def test(out: dict, events: Path, live: bool) -> dict:
    limit = out["limit_db"]
    if limit is None:
        return out | {"verdict": "failed"}
    q = quiet(TEST, limit, live)
    known = {n: judge(n, json.loads((events / f"event_{n}.json").read_text()), limit, live) for n in PLACES}
    seen = [v for v in known.values() if v["tested"]]
    found = sum(v["found"] for v in seen)
    ok = 2 * found >= len(seen) and q["per_1000km2_year"] <= MAX_PER_1000KM2_YEAR["test"]
    return out | {"quiet_test": q, "known_lakes": known, "lakes_with_a_testable_pass": len(seen), "found": found,
                  "verdict": "passed" if ok else "failed"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["choose", "test"])
    ap.add_argument("--events", type=Path)
    a = ap.parse_args()
    path = C.ROOT / "research" / "results" / "new_lakes_rule.json"
    if a.step == "choose":
        out = {"registered": choose(False), "overlaps_at_the_limit": choose(True)}
    else:
        old = json.loads(path.read_text())
        out = {k: test(old[k], a.events, k == "overlaps_at_the_limit") for k in ("registered", "overlaps_at_the_limit")}
        out["decision"] = "adopted" if all(v["verdict"] == "passed" for v in out.values()) else "failed"
    C.save_json(out, "new_lakes_rule")
    print("decision:", out.get("decision"))
    for k in ("registered", "overlaps_at_the_limit"):
        v = out[k]
        print(k, "| limit", v["limit_db"], "| verdict", v.get("verdict"), "| found", v.get("found"), "of", v.get("lakes_with_a_testable_pass"))
        for x in ("chosen", "quiet_test"):
            if v.get(x):
                print("  ", x, {y: z for y, z in v[x].items() if y != "list"})
        if a.step == "choose":
            print("  ", [(t["limit_db"], t["reports"], t["per_1000km2_year"]) for t in v["table"]])
        for n, j in v.get("known_lakes", {}).items():
            print("  ", n, {y: z for y, z in j.items() if y != "report"})


if __name__ == "__main__":
    main()

"""Does the annotation alone predict the false motion? Test at Blatten and Piz Scerscen, which had no part in finding the rule.

    python research/geolocation_check.py blatten 2023-01-01 2024-07-01

Measured: displacement of ~1 km² cells between images of one satellite and one slice cut (exp_position_states.py, done before the
rule was known). Predicted: change of the archive's error between the two images, seen along the downslope direction of each cell, after flat
ground has been subtracted.
"""

from __future__ import annotations

import json
import sys
import urllib.error
from concurrent.futures import ThreadPoolExecutor

import common as C
import numpy as np
from geolocation import annotation
from scipy.stats import spearmanr

from himsat.detect.slip import LOOK_AZIMUTH
from himsat.geo.grid import Grid, to_lonlat
from himsat.ingest.stac import Catalog


def nmad(x: np.ndarray) -> float:
    return float(1.4826 * np.median(np.abs(x - np.median(x))))


def main(area: str, first: str, last: str) -> None:
    meta = json.loads((C.DATA / area / "meta.json").read_text())
    grid, st = Grid(**meta["grid"]), np.load(C.DATA / area / "static.npz")
    state = {f"{t['orbit']:03d}": t["state"] for t in meta["tracks"]}
    pairs = [p for p in json.loads((C.DATA / area / "position_pairs.json").read_text()) if first <= p["from"] and p["to"] < last]
    cells = sorted({c for p in pairs for c in p["cells"]})
    incidence = {f"{t['orbit']:03d}": t["incidence"] for t in meta["tracks"]}
    lon, lat, elev, east, north, slope = [], [], [], [], [], []
    for c in cells:
        r, k = (int(v) for v in c.split("_"))
        s = np.s_[int(r * 10 / 3):int(np.ceil((r + 1) * 10 / 3)), int(k * 10 / 3):int(np.ceil((k + 1) * 10 / 3))]
        w = (st["elev"][s] >= C.WATCH_MIN_ELEV[area]) & (st["slope"][s] >= 15)
        w = w if w.any() else np.ones_like(w)
        x, y = to_lonlat(grid.x0 + (k + 0.5) * 1000, grid.y0 - (r + 0.5) * 1000, grid.epsg)
        for a, v in ((lon, x), (lat, y), (elev, st["elev"][s][w].mean()), (east, st["asp_e"][s][w].mean()), (north, st["asp_n"][s][w].mean()),
                     (slope, st["slope"][s][w].mean())):
            a.append(float(v))
    lon, lat, elev, east, north, slope = map(np.array, (lon, lat, elev, east, north, slope))
    from datetime import datetime

    items: dict[tuple[str, str], list[str]] = {}
    for it in Catalog().search_s1(tuple(meta["bbox"]), datetime.fromisoformat(first), datetime.fromisoformat(last)):
        items.setdefault((f"{it.relative_orbit:03d}", f"{it.datetime:%Y-%m-%d}"), []).append(it.id)
    need = sorted({(p["track"], p[k]) for p in pairs for k in ("from", "to")})

    def error(key):
        out = np.full(len(cells), np.nan)
        for i in sorted(items.get(key, [])):
            try:
                e = annotation(i, C.DATA / "geolocation").error(lon, lat, elev)
            except urllib.error.HTTPError as x:  # a few images have no GRD entry in the catalogue
                print("  no annotation for", i[:32], x.code)
                continue
            out = np.where(np.isfinite(out), out, e)
        return out

    with ThreadPoolExecutor(8) as ex:
        err = dict(zip(need, ex.map(error, need), strict=True))
    rows = []
    for p in pairs:
        de = err[(p["track"], p["to"])] - err[(p["track"], p["from"])]
        d = np.array([p["cells"].get(c, (np.nan,))[0] for c in cells])
        # An error in ground range moves flat ground by itself, and a slope by itself times f: a slope that falls away from the
        # radar spreads the same range over less ground. The pipeline subtracts what flat, stable ground does, so f - 1 is left.
        look, theta = np.radians(LOOK_AZIMUTH[state[p["track"]]]), np.radians(incidence[p["track"]])
        away = np.sin(look) * east + np.cos(look) * north  # +1: the slope falls away from the radar
        f = 1.0 / np.maximum(1.0 + np.tan(np.radians(slope)) * away / np.tan(theta), 0.3)
        pred = de * (f - 1.0) * away
        ok = np.isfinite(d) & np.isfinite(pred)
        if ok.sum() < 30:
            continue
        rows.append({"track": p["track"], "from": p["from"], "to": p["to"], "change_m": round(float(np.max(np.abs(de[ok]))), 2),
                     "spread_m": round(nmad(d[ok]), 2), "rho": round(float(spearmanr(d[ok], pred[ok])[0]), 2)})
    big, small = [r for r in rows if r["change_m"] >= 1], [r for r in rows if r["change_m"] < 1]
    m = lambda rs, k: round(float(np.median([r[k] for r in rs])), 2) if rs else None  # noqa: E731
    out = {"pairs": len(rows), "change_of_error_1_m_or_more": {"pairs": len(big), "median_spread_m": m(big, "spread_m"), "median_map_rho": m(big, "rho")},
           "below_1_m": {"pairs": len(small), "median_spread_m": m(small, "spread_m"), "median_map_rho": m(small, "rho")},
           "rank_correlation_change_and_spread": round(float(spearmanr([r["change_m"] for r in rows], [r["spread_m"] for r in rows])[0]), 2),
           "share_of_maps_with_rho_over_0.5": {"big": round(np.mean([r["rho"] > 0.5 for r in big]), 2) if big else None,
                                                "small": round(np.mean([r["rho"] > 0.5 for r in small]), 2) if small else None}, "rows": rows}
    C.save_json(out, f"geolocation_{area}")
    print(area, json.dumps({k: v for k, v in out.items() if k != "rows"}))
    for t in sorted({r["track"] for r in rows}):
        q = [r for r in rows if r["track"] == t]
        b = [r for r in q if r["change_m"] >= 1]
        print("  track", t, "pairs", len(q), "with a change:", len(b), "| map correlation there", m(b, "rho"), "| spread", m(b, "spread_m"), "against",
              m([r for r in q if r["change_m"] < 1], "spread_m"))


if __name__ == "__main__":
    main(*sys.argv[1:4])

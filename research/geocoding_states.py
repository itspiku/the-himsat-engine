"""Finding 13: images of ONE satellite with the SAME slices sit in different positions on steep slopes.

    python research/geocoding_states.py <hindcast database> [first day] [last day]

Uses the displacement of every ~1 km² watch cell, as the alerting pipeline measured it, for all pairs of one satellite and
one slice cut. Two tests that real motion cannot pass:

* repeat: maps of two pairs that share no image should be unrelated, apart from steady flow (always downhill);
* reversal: such maps should never be strongly NEGATIVELY related, because slopes do not move back uphill.
"""

from __future__ import annotations

import itertools
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
from scipy.stats import spearmanr

OUT = Path(__file__).parent / "results" / "geocoding_states.json"


def displacement_maps(db: str, first: str, last: str) -> dict[int, dict[tuple[str, str], dict[str, float]]]:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    maps: dict[int, dict] = {}
    for orbit, a, b, cell, v in con.execute(
            "select orbit, pair_start, pair_end, cell, v from cell_velocities where pair_start >= ? and pair_end <= ?",
            (first, last + "T23:59")):
        days = (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 86400
        maps.setdefault(orbit, {}).setdefault((a[:10], b[:10]), {})[cell] = v * days
    return maps


def spread(x: np.ndarray) -> float:
    q1, q3 = np.percentile(x, [25, 75])
    return float((q3 - q1) / 1.349)


def main(db: str, first: str = "2026-06-10", last: str = "2026-09-10") -> None:
    out = {"period": [first, last], "unit": "m, downslope, per pair", "orbits": {}}
    for orbit, maps in sorted(displacement_maps(db, first, last).items()):
        pairs = sorted(p for p in maps if len(maps[p]) >= 200)
        disjoint = []
        for p, q in itertools.combinations(pairs, 2):
            common = sorted(maps[p].keys() & maps[q].keys())
            if set(p) & set(q) or len(common) < 200:
                continue
            rho = float(spearmanr([maps[p][c] for c in common], [maps[q][c] for c in common])[0])
            disjoint.append({"pairs": [p, q], "rho": round(rho, 2), "cells": len(common)})
        disjoint.sort(key=lambda d: -abs(d["rho"]))
        rhos = np.array([d["rho"] for d in disjoint])
        res = {
            "pairs": [{"pair": p, "cells": len(maps[p]), "spread_m": round(spread(np.array(list(maps[p].values()))), 2)}
                      for p in pairs],
            "pairs_without_common_image": len(rhos),
            "largest_rho": float(rhos.max()), "smallest_rho": float(rhos.min()),
            "share_abs_rho_over_0.5": round(float(np.mean(np.abs(rhos) > 0.5)), 2),
            "strongest": disjoint[:10],
        }
        out["orbits"][str(orbit)] = res
        s = [x["spread_m"] for x in res["pairs"]]
        print(f"orbit {orbit}: {len(pairs)} pairs, spread {min(s)}-{max(s)} m; {len(rhos)} pairs of pairs without a common "
              f"image: rho {rhos.min():+.2f} to {rhos.max():+.2f}, |rho| > 0.5 in {np.mean(np.abs(rhos) > 0.5):.0%}")
    OUT.write_text(json.dumps(out, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:4])

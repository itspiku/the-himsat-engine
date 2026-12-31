"""How large would slip at the failed slope have had to be? Injection at the source, same images and thresholds.

    python research/exp_at_source.py rasuwa levelled
"""

from __future__ import annotations

import json
import sys
from datetime import datetime

import common as C
import experiments as X
import numpy as np
from heldout import EVENTS, usable_since

from himsat.risk.sequential import network_thresholds


def main(event: str, mode: str = "strict", measure: str = "slip") -> None:
    name, when, lat, lon, begin, ref, since = EVENTS[event]
    tf = (datetime.fromisoformat(when) - datetime(1970, 1, 1)).total_seconds() / 86400
    until = C.date(tf + 1)
    first = since if mode == "levelled" else usable_since(name, ref, since, until)
    scene = X.Scene
    if measure == "match":
        from match_loss import LossScene as scene  # noqa: N813
    sc = scene(name, ref, until, X.Design(level=mode == "levelled"), heldout=True, since=first)
    p = sc.period(begin, until)
    thr = network_thresholds(sc.level(np.where(p["units"], sc.z, np.nan)), p["passes_per_year"], 5)
    r0, c0 = sc.area.rowcol(lon, lat)
    around = [(r, c) for r in range(r0 - 3, r0 + 4, 2) for c in range(c0 - 3, c0 + 4, 2) if np.hypot(r - r0, c - c0) * 0.3 <= 1.0]
    near = [(r, c) for r, c in around if p["units"][r * sc.ncol + c]]
    k = (sc.day < tf) & (sc.day >= tf - 90)
    out = {"positions": len(around), "positions_scored": len(near)}
    for days in (24, 48, 90):
        for total in (0.4, 1.0, 2.0, 4.0, 8.0) if measure == "slip" else (0.2, 0.3, 0.5, 0.8):
            key = f"{total:g} m in {days} d" if measure == "slip" else f"{total:.0%} in {days} d"
            hit, lead = [], []
            for r, c in near:  # one 900 m patch at a time, centred on each unit near the source
                where = np.zeros(sc.watch.shape, bool)
                where[r - 1:r + 2, c - 1:c + 2] = True
                one = np.zeros(sc.watch.shape, bool)
                one[r, c] = True
                seen = total * X.response(total) if measure == "slip" else total
                z = sc.injected(X.accelerating(tf, days, seen), where, one)[:, [r * sc.ncol + c]]
                a = np.flatnonzero((sc.level(z)[:, 0] > thr) & k)
                hit.append(len(a) > 0)
                lead.append(tf - sc.day[a[0]] if len(a) else np.nan)
            out[key] = {"found": round(float(np.mean(hit)), 2), "n": len(hit),
                                              "median_lead_d": round(float(np.nanmedian(lead)), 1) if any(hit) else None}
            print(event, mode, measure, key, out[key], flush=True)
    (C.ROOT / "research" / "results" / f"at_source_{event}_{mode}{'' if measure == 'slip' else '_match'}.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:])

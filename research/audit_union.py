"""Alarm passes per year when both measures run side by side, as in the live layer (budget 5 each), 2024 - 2025.

    python research/audit_union.py
"""

from __future__ import annotations

import common as C
import experiments as X
import numpy as np
from match_loss import LossScene

from himsat.risk.sequential import network_thresholds, poisson_interval


def alarm_days(sc: X.Scene, start: str, end: str) -> set[float]:
    p = sc.period(start, end)
    lv = sc.level(np.where(p["units"], sc.z, np.nan))
    thr = network_thresholds(lv, p["passes_per_year"], 5)
    hit = (lv[p["i0"]:p["i1"]] > thr[p["i0"]:p["i1"], None]).any(1)
    return {round(float(d), 2) for d in sc.day[p["i0"]:p["i1"]][hit]}


out = {}
for name in ("lhende", "khumbu"):
    both = [alarm_days(s(name, 2023, X.AUDIT[1], X.Design()), *X.AUDIT) for s in (X.Scene, LossScene)]
    n = len(both[0] | both[1])
    out[name] = {"motion": len(both[0]), "loss_of_match": len(both[1]), "either": n, "either_per_year": n / 2,
                 "ci": [round(v, 1) for v in poisson_interval(n, 2.0)]}
    print(name, out[name], flush=True)
C.save_json(out, "audit_union")

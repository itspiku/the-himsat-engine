"""Was the failing slope unusual at all? Rank of the source among random places, without any threshold.

For every pass of the last 90 days the largest score within 1 km of the source is compared with the largest
score within 1 km of every other place that has a similar number of watched units. A rank of 0.5 is what a
place without any signal gets on average. Reported as is; it was not part of the frozen protocol.

    python research/source_rank.py
"""


import sys

import common as C
import numpy as np

MATCH = sys.argv[1:] == ["match"]  # the measure of PROTOCOL_MATCH.md instead of slip
RUNS = {"rasuwa": ("lhende", "rasuwa_levelled"), "chamoli": ("chamoli", "chamoli_strict"),
        "blatten": ("blatten", "blatten_levelled"), "scerscen": ("scerscen", "scerscen_strict"),
        "brienz": ("brienz", "brienz_strict")}
out = {}
for event, (area, run) in RUNS.items():
    f = C.DATA / area / f"heldout_{run}{'_match' if MATCH else ''}.npz"
    if not f.exists():
        continue
    z = np.load(f, allow_pickle=True)
    day, lv, units, near = z["day"], z["level"], z["units"], z["near"]
    n = z["slip"].shape[-1]
    r, c = np.divmod(np.arange(lv.shape[1]), n)
    cols = np.flatnonzero(near)
    r0, c0 = r[cols].mean(), c[cols].mean()
    rad = np.hypot(r[cols] - r0, c[cols] - c0).max()
    use = np.flatnonzero(units)
    places = []
    for h in use:
        d = np.hypot(r - r[h], c - c[h])
        m = units & (d <= rad)
        if 0.6 * len(cols) <= m.sum() <= 1.5 * len(cols) and np.hypot(r[h] - r0, c[h] - c0) > 2 * rad:
            places.append(np.flatnonzero(m))
    k = np.flatnonzero((day >= z["tf"] - 90) & (day < z["tf"]))
    ranks, tops = [], []
    for t in k:
        src = lv[t][cols].max()
        if not np.isfinite(src):
            continue
        other = np.array([lv[t][p].max() for p in places])
        other = other[np.isfinite(other)]
        if len(other) >= 20:
            ranks.append(np.mean(other >= src))
            tops.append(src)
    best = max(lv[t][cols].max() for t in k)
    others = np.array([max(lv[t][p].max() for t in k) for p in places])
    out[event] = {"units_near": len(cols), "places": len(places), "passes": len(ranks),
                  "median_share_of_places_higher": round(float(np.median(ranks)), 3),
                  "last_pass": round(float(ranks[-1]), 3),
                  "highest_in_90_d_share_of_places_higher": round(float(np.mean(others >= best)), 3)}
    print(event, out[event])
C.save_json(out, "source_rank_match" if MATCH else "source_rank")

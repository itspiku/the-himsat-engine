"""After the tests: what do the images show at the source itself? Description only, nothing is tuned on it.

Single 300 m cells instead of 900 m units: height of the best match and slip at the peak of the stacked
curve, for the cells within 600 m of the source, against the scene median.

    python research/source_view.py brienz 2022 2023-06-16 46.6720 9.5990
"""

import sys
import warnings

import common as C
import numpy as np

import himsat.detect.profiles as P
from himsat.detect.profiles import SLIPS, unit_slip

warnings.simplefilter("ignore")
P.MIN_CHIPS = 1  # a single cell holds few chips
name, ref, until, lat, lon = sys.argv[1], int(sys.argv[2]), sys.argv[3], float(sys.argv[4]), float(sys.argv[5])
a = C.load(name, heldout=True, ref=ref, kind="P")
r0, c0 = a.rowcol(lon, lat)
rr, cc = np.indices(a.elev.shape)
near = np.hypot(rr - r0, cc - c0) * 0.3 <= 0.6
steep = (a.elev >= C.WATCH_MIN_ELEV[name]) & (a.slope >= 20)
for t in a.tracks:
    sens = np.hypot(t.pe, t.pn)
    k = np.flatnonzero((t.day < C.day(until)) & (t.day >= C.day(until) - 170))
    print(t.name, "cells", int((near & steep).sum()), "sensitivity", np.round(np.median(sens[near & steep]), 2))
    for i in k:
        with np.errstate(invalid="ignore", divide="ignore"):
            peak = np.nanmax(t.sums[i], axis=-1) / np.where(t.n[i] > 0, t.n[i], np.nan)
        slip = unit_slip(t.sums[i], t.n[i], size=1)
        m = near & steep & (sens >= 0.4) & np.isfinite(slip)
        if m.any():
            edge = np.mean(np.abs(slip[m]) > SLIPS.max() - 1.5)
            print("  ", C.date(t.day[i]), f"match near {np.nanmedian(peak[m]):.2f} scene {np.nanmedian(peak[steep]):.2f}",
                  f"slip median {np.median(slip[m]):+.1f} max {slip[m].max():+.1f} m at edge {edge:.0%}", "n", int(m.sum()))

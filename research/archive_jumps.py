"""Every jump of the archive in the slope series of Lhende: date, size and match (findings 2, 5 and 11b).

    python research/profile_sums.py lhende --ref 2021 --since 2020-08-01 --until 2024-01-01   # first
    python research/archive_jumps.py

The size is the spread over all slopes of the median of the three images after a date minus that of the five before.
"""

from __future__ import annotations

import common as C
import numpy as np

from himsat.detect.profiles import match_quality, unit_slip
from himsat.detect.slip_series import _median, nmad, remove_common_mode, version_breaks

out = []
for ref, since, until in ((2021, "2020-08-01", "2024-01-01"), (2025, "2022-08-01", "2026-08-26")):
    a = C.load("lhende", heldout=True, ref=ref, kind="P")
    watch = (a.elev >= C.WATCH_MIN_ELEV["lhende"]) & (a.slope >= 20)
    for t in a.tracks:
        k = (t.day >= C.day(since)) & (t.day < C.day(until))
        day, sat = t.day[k], t.sat[k]
        y = np.stack([unit_slip(p, n) for p, n in zip(t.sums[k], t.n[k], strict=True)])
        y = remove_common_mode(y, np.where(np.isfinite(y), 0.3, np.nan), t.pe, t.pn, a.elev)
        y[:, ~(watch & t.visible)] = np.nan
        m = np.array([match_quality(p, n, watch) for p, n in zip(t.sums[k], t.n[k], strict=True)])
        v = y.reshape(len(y), -1)
        usual = np.nanmedian([nmad(_median(v[i:i + 3]) - _median(v[i - 5:i])) for i in range(5, len(v) - 2)])
        for i in version_breaks(y):
            out.append({"reference": ref, "track": t.name, "last_before": C.date(day[i - 1]), "first_after": C.date(day[i]),
                        "satellites": f"{sat[i - 1]}>{sat[i]}", "jump_m": round(float(nmad(_median(v[i:i + 3]) - _median(v[i - 5:i]))), 1),
                        "usual_m": round(float(usual), 2), "match": [round(float(np.median(m[max(i - 5, 0):i])), 2), round(float(np.median(m[i:i + 3])), 2)]})
            print(out[-1], flush=True)
C.save_json(out, "archive_jumps")

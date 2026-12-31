"""Run one held-out event exactly as written in PROTOCOL.md.

    python research/profile_sums.py lhende --ref 2025 --until 2026-08-26   # first, for each event
    python research/heldout.py rasuwa
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta

import common as C
import experiments as X
import numpy as np

from himsat.detect.profiles import unit_slip
from himsat.detect.slip_series import remove_common_mode, version_breaks
from himsat.risk.sequential import network_thresholds

# area, failure time (UTC), lat, lon, start of evaluation, reference year, earliest image
EVENTS = {
    "rasuwa": ("lhende", "2026-08-26T02:52:00", 28.2890, 85.5300, "2026-01-01", 2025, "2022-08-01"),
    "blatten": ("blatten", "2025-05-28T13:24:00", 46.3990, 7.8410, "2025-01-01", 2024, "2022-08-01"),
    "scerscen": ("scerscen", "2024-04-14T04:56:00", 46.3783, 9.9007, "2024-01-01", 2023, "2022-08-01"),
    "brienz": ("brienz", "2023-06-15T21:00:00", 46.6720, 9.5990, "2023-01-01", 2022, "2022-08-01"),
    "chamoli": ("chamoli", "2021-02-07T04:51:00", 30.3750, 79.7320, "2020-08-01", 2019, "2018-01-01"),
}
WINDOW, RADIUS_KM, FAR_KM = 90.0, 1.0, 3.0


def usable_since(name: str, ref: int, since: str, until: str) -> dict[str, str | None]:
    """Per track: first image after its latest version change, or None if fewer than 10 reference images follow.

    Looks only at images before ``until`` and only at scene-wide jumps."""
    a, out = C.load(name, heldout=True, ref=ref, kind="P"), {}
    for t in a.tracks:
        k = (t.day >= C.day(since)) & (t.day < C.day(until))
        y = np.stack([unit_slip(p, n) for p, n in zip(t.sums[k], t.n[k], strict=True)])
        y = remove_common_mode(y, np.where(np.isfinite(y), 0.3, np.nan), t.pe, t.pn, a.elev)
        y[:, (a.elev < C.WATCH_MIN_ELEV[name]) | (a.slope < 20)] = np.nan
        br = version_breaks(y)
        start = t.day[k][br[-1]] if br else C.day(since)
        n = int(((t.day >= max(start, C.day(f"{ref}-01-01"))) & (t.day < C.day(f"{ref + 1}-01-01"))).sum())
        out[t.name] = C.date(start) if n >= 10 else None
        print("  track", t.name, "images", int(k.sum()), "changes", [C.date(t.day[k][i]) for i in br], "reference images", n, "->", out[t.name])
    return out


def main(event: str, mode: str = "strict", measure: str = "slip") -> None:
    name, when, lat, lon, begin, ref, since = EVENTS[event]
    t_fail = datetime.fromisoformat(when)
    tf = (t_fail - datetime(1970, 1, 1)).total_seconds() / 86400
    until = (t_fail + timedelta(days=1)).strftime("%Y-%m-%d")
    levelled = mode == "levelled"  # Amendment 1
    first = since if levelled else usable_since(name, ref, since, until)
    scene = X.Scene
    if measure == "match":  # PROTOCOL_MATCH.md
        from match_loss import LossScene as scene  # noqa: N813
    tag = f"{event}_{mode}" + ("" if measure == "slip" else f"_{measure}")
    out: dict = {"event": event, "mode": mode, "measure": measure, "usable_since": first}
    sc = None
    if levelled or any(first.values()):
        sc = scene(name, ref, until, X.Design(level=levelled), heldout=True, since=first)
        out["version_changes"] = sc.breaks
    if sc is None or not sc.tracks:
        out["evaluable"] = False
        print("NOT EVALUABLE: no track has enough images in one archive version")
    else:
        keep = sc.day < tf
        assert keep.all() or sc.day[~keep].min() > tf
        p = sc.period(begin, until)
        z = np.where(p["units"], sc.z, np.nan)
        z[~keep] = np.nan
        lv = sc.level(z)
        r0, c0 = sc.area.rowcol(lon, lat)
        rr, cc = np.divmod(np.arange(z.shape[1]), sc.ncol)
        dist = np.hypot(rr - r0, cc - c0) * sc.area.meta["cell_m"] / 1000
        near, last = (dist <= RADIUS_KM) & p["units"], keep & (sc.day >= tf - WINDOW)
        out |= {"evaluable": True, "tracks": [t[0].name for t in sc.tracks], "units": int(p["units"].sum()), "units_near": int(near.sum()),
                "passes_last_90_d": int(last.sum()),
                "passes_scored_near_source": int((last & np.isfinite(lv[:, near]).any(1)).sum()) if near.any() else 0,
                "budgets": {}}
        for f in (5, 2, 20):
            thr = network_thresholds(lv, p["passes_per_year"], f)
            hit = (lv > thr[:, None]) & keep[:, None]
            t_near = np.flatnonzero(hit[:, near].any(1) & last)
            recent = hit[last].any(0)
            far = np.flatnonzero(p["units"] & (dist >= FAR_KM))
            # the same circle as for the source (a square until 31 December 2026, which gave slightly higher rates)
            hr, hc = rr[recent], cc[recent]
            km = sc.area.meta["cell_m"] / 1000
            chance = np.mean([(np.hypot(hr - rr[h], hc - cc[h]) * km <= RADIUS_KM).any() for h in far]) if len(far) else np.nan
            i0 = p["i0"]
            t, h = np.nonzero(hit[i0:])
            out["budgets"][f] = {
                "detected": bool(len(t_near)), "lead_days": round(float(tf - sc.day[t_near[0]]), 1) if len(t_near) else None,
                "threshold_finite": bool(np.isfinite(thr[last]).any()), "chance": round(float(chance), 3),
                "highest_level_near": round(float(lv[last][:, near].max()), 2) if near.any() else None,
                "threshold_at_end": round(float(thr[last][-1]), 2),
                "alarm_passes_in_area": len(set(t.tolist())), "episodes_in_area": X.clusters([(int(a) + i0, int(b)) for a, b in zip(t, h, strict=True)], sc.day, sc.ncol),
                "evaluated_years": round(p["years"], 2)}
        rank = [(lv[t][p["units"]] >= lv[t][near].max()).mean() for t in np.flatnonzero(last) if near.any() and np.isfinite(lv[t][near]).any()]
        out["share_of_slopes_above_source"] = {"median": round(float(np.median(rank)), 3), "last": round(float(rank[-1]), 3)} if rank else None
        np.savez_compressed(C.DATA / name / f"heldout_{tag}.npz", day=sc.day, track=sc.looks["track"], level=lv.astype("float32"),
                            z=z.astype("float32"), slip=sc.looks["slip"].astype("float32"), sd=sc.looks["sd"].astype("float32"),
                            thr5=network_thresholds(lv, p["passes_per_year"], 5), near=near, dist=dist, units=p["units"], tf=tf, rc=(r0, c0))
    print(json.dumps(out, indent=1))
    (C.ROOT / "research" / "results").mkdir(exist_ok=True)
    (C.ROOT / "research" / "results" / f"heldout_{tag}.json").write_text(json.dumps(out, indent=1), newline="\n")


if __name__ == "__main__":
    main(*sys.argv[1:])

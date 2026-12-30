"""Development, false-alarm audit and injection tests on quiet years.

    python research/experiments.py dev lhende        # compare designs on 2020-2023
    python research/experiments.py audit lhende      # observed against budgeted false alarms, 2024-2025
"""

from __future__ import annotations

import json
import sys
import warnings
from dataclasses import asdict, dataclass, replace

import common as C
import numpy as np

from himsat.risk.sequential import ConformalSR, budget_threshold, poisson_interval

warnings.simplefilter("ignore", RuntimeWarning)


@dataclass(frozen=True)
class Design:
    size: int = 3  # slope unit = size x 300 m
    order: int = 1  # common-mode polynomial in height
    window: float = 730.0  # days of own history
    gap: float = 0.0  # days left out before the present
    trend_prior: float = 1.0  # m/yr of steady creep considered ordinary
    min_sens: float = 0.4


class Prepared:
    """Slip series of one area with the parts that injections do not change computed once."""

    def __init__(self, area: C.Area, g: Design):
        self.area, self.g = area, g
        self.watch = (area.elev >= 3300) & (area.slope >= 20)
        self.series = []
        for tr in area.tracks:
            r = C.solve(tr.sums, g.size)
            y = C.remove_common_mode(r["slip"], r["se"], tr, area.elev, g.order)
            y[:, np.hypot(tr.pe, tr.pn) < g.min_sens] = np.nan
            self.series.append((tr, r["slip"] - y, np.isnan(y)))

    def looks(self, slip_of=None, where: np.ndarray | None = None) -> dict:
        """``slip_of(days)`` metres are added to the base cells in ``where`` before solving."""
        per: dict[str, list] = {}
        for tr, cm, bad in self.series:
            sums = tr.sums
            if slip_of is not None:
                sums = inject(sums, slip_of(tr.day), where)
            y = C.solve(sums, self.g.size)["slip"] - cm
            y[bad] = np.nan
            per.setdefault(tr.name, []).append(
                (tr.day, *C.causal_residual(y, tr.day, window=self.g.window, gap=self.g.gap, trend_prior=self.g.trend_prior)))
        rows = []
        for name, ps in per.items():
            for d in sorted({round(x, 3) for p in ps for x in p[0]}):
                num, den = 0.0, 0.0
                for dd, res, sd in ps:
                    k = np.flatnonzero(np.abs(dd - d) < 2e-3)
                    if k.size:
                        ok = np.isfinite(res[k[0]])
                        w = np.where(ok, 1.0 / np.nan_to_num(sd[k[0]], nan=1.0)**2, 0.0)
                        num, den = num + w * np.nan_to_num(res[k[0]]), den + w
                rows.append((d, name, np.where(den > 0, num / np.sqrt(np.maximum(den, 1e-9)), np.nan)))
        rows.sort(key=lambda r: r[0])
        s = np.stack([r[2] for r in rows])
        s[:, ~self.watch] = np.nan
        return {"day": np.array([r[0] for r in rows]), "track": np.array([r[1] for r in rows]), "z": s}


def inject(sums: np.ndarray, slip: np.ndarray, where: np.ndarray) -> np.ndarray:
    """Move the image content of the base cells ``where`` by ``slip`` metres (exact in the linear regime)."""
    k = {n: i for i, n in enumerate(C.KEEP)}
    out = sums.copy()
    s = slip[:, None] * 1.0
    m = where
    q, qr, qq, qd = (sums[:, k[n]][:, m] for n in ("q", "qr", "qq", "qd"))
    out[:, k["d"]][:, m] = sums[:, k["d"]][:, m] - s * q
    out[:, k["rd"]][:, m] = sums[:, k["rd"]][:, m] - s * qr
    out[:, k["qd"]][:, m] = qd - s * qq
    out[:, k["dd"]][:, m] = sums[:, k["dd"]][:, m] - 2 * s * qd + s**2 * qq
    return out


def run(z: np.ndarray, threshold: float, start: int = 0, stop: int | None = None) -> dict:
    """Detector over all looks; alarms counted from ``start`` with a restart after each alarm.

    An alarm episode closes after 60 days without evidence above the threshold being possible again
    simply because the evidence restarts from zero.
    """
    d = ConformalSR(int(np.prod(z.shape[1:])))
    alarms, ev = [], np.zeros(z.shape, "float32")
    for t, s in enumerate(z[:stop]):
        if t == start:
            d.m[:] = 0.0
        e = d.update(s.ravel()).copy()
        ev[t] = e.reshape(z.shape[1:])
        hit = np.flatnonzero(e >= threshold)
        if hit.size:
            if t >= start:
                alarms += [(t, int(h)) for h in hit]
            d.reset(hit)
    return {"alarms": alarms, "evidence": ev}


def clusters(alarms: list, days: np.ndarray, ncol: int, cells: int = 3, gap: float = 60.0) -> int:
    """Alarm episodes a duty officer would see: neighbouring units within 60 days count once."""
    groups: list[list[tuple[float, int, int]]] = []
    for t, h in alarms:
        p = (days[t], h // ncol, h % ncol)
        near = [g for g in groups if any(p[0] - q[0] <= gap and abs(p[1] - q[1]) <= cells and abs(p[2] - q[2]) <= cells for q in g)]
        merged = [p] + [q for g in near for q in g]
        groups = [g for g in groups if g not in near] + [merged]
    return len(groups)


def false_alarms(p: Prepared, lk: dict, start: str, end: str, budget: float) -> dict:
    z, days = lk["z"], lk["day"]
    i0, i1 = np.searchsorted(days, [C.day(start), C.day(end)])
    years = (C.day(end) - C.day(start)) / 365.25
    seen = np.isfinite(z[i0:i1]).sum(axis=0)
    units = seen >= 10 * years
    n_look = float(seen[units].mean()) / years
    b = budget_threshold(int(units.sum()), n_look, budget)
    r = run(np.where(units, z, np.nan), b, i0, i1)
    zz = z[i0:i1][:, units]
    n = clusters(r["alarms"], days, z.shape[2])
    return {"units": int(units.sum()), "looks_per_year": round(n_look, 1), "threshold": round(b), "years": round(years, 2),
            "budget_per_year": budget, "unit_alarms_per_year": round(len(r["alarms"]) / years, 2),
            "episodes_per_year": round(n / years, 2), "episodes_ci": [round(v, 2) for v in poisson_interval(n, years)],
            "z3_exceedances_per_year": int((zz >= 3).sum() / years)}


def accelerating(tf: float, duration: float, total: float):
    """Inverse-velocity slip (Fukuzono, α = 2) that starts ``duration`` days before failure ``tf`` and
    reaches ``total`` metres two days before it."""
    def f(days: np.ndarray) -> np.ndarray:
        left = np.clip(tf - days, 2.0, duration)
        return np.where(days < tf, total * np.log(duration / left) / np.log(duration / 2.0), 0.0)
    return f


def completeness(p: Prepared, tfs: list[str], budget: float, slips, duration: float, patch: int, base: dict) -> list[dict]:
    """Fraction of injected slopes that alarm before failure, at the budgeted threshold."""
    rows, z0, days = [], base["z"], base["day"]
    shp = p.watch.shape
    step = p.g.size + patch + 1  # patches far enough apart not to share a slope unit
    for total in slips:
        hit = lead_ok = n = 0
        leads = []
        for j, tf in enumerate(tfs):
            t1 = C.day(tf)
            i0, i1 = np.searchsorted(days, [t1 - 365, t1])
            seen = np.isfinite(z0[i0:i1]).sum(axis=0)
            units = seen >= 10
            b = budget_threshold(int(units.sum()), float(seen[units].mean()), budget)
            where, centres = np.zeros(shp, bool), []
            for r in range(2 + j % step, shp[0] - patch - 1, step):
                for c in range(2 + (3 * j) % step, shp[1] - patch - 1, step):
                    cr, cc = r + patch // 2, c + patch // 2
                    if units[cr, cc]:
                        where[r:r + patch, c:c + patch] = True
                        centres.append((cr, cc))
            z = p.looks(accelerating(t1, duration, total), where)["z"]
            det = ConformalSR(len(centres))
            cr, cc = np.array(centres).T
            first = np.full(len(centres), np.nan)
            for t in range(i1):
                if t == i0:
                    det.m[:] = 0.0
                e = det.update(z[t][cr, cc])
                h = (e >= b) & np.isnan(first) & (days[t] >= t1 - duration)
                first[h] = t1 - days[t]
                det.reset(e >= b)
            n += len(centres)
            hit += int(np.isfinite(first).sum())
            lead_ok += int((first >= 7).sum())
            leads += list(first[np.isfinite(first)])
        rows.append({"slip_m": total, "duration_d": duration, "patch_m": patch * 300, "n": n, "detected": round(hit / n, 3),
                     "detected_7d_ahead": round(lead_ok / n, 3), "median_lead_d": round(float(np.median(leads)), 1) if leads else None})
    return rows


def dev(name: str) -> None:
    area = C.load(name)
    designs = {"base": Design(), "600 m unit": Design(size=2), "1500 m unit": Design(size=5), "no common mode": Design(order=-1),
               "30-day gap": Design(gap=30.0), "1-year history": Design(window=365.0), "no trend": Design(trend_prior=0.01),
               "3-year history": Design(window=1095.0)}
    out = {}
    for label, g in designs.items():
        p = Prepared(area, replace(g, order=max(g.order, 0)) if g.order >= 0 else g)
        lk = p.looks()
        fa = false_alarms(p, lk, "2021-07-01", "2024-01-01", 5.0)
        comp = completeness(p, ["2022-08-26", "2023-02-10", "2023-08-26"], 5.0, (0.5, 1.0, 2.0), 48.0, 3, lk)
        out[label] = {"design": asdict(g), "false_alarms": fa, "completeness": comp}
        print(label, json.dumps(fa), "\n   ", [(c["slip_m"], c["detected"], c["detected_7d_ahead"]) for c in comp], flush=True)
    (C.DATA / name / "dev.json").write_text(json.dumps(out, indent=1))


def audit(name: str) -> None:
    p = Prepared(C.load(name), Design())
    lk = p.looks()
    rows = [false_alarms(p, lk, "2024-01-01", "2026-01-01", b) for b in (0.5, 1, 2, 5, 10, 20, 50)]
    for r in rows:
        print(json.dumps(r), flush=True)
    (C.DATA / name / "audit.json").write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    {"dev": dev, "audit": audit}[sys.argv[1]](sys.argv[2])

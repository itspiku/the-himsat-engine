"""False alarms and detection on quiet years, using exactly the functions the live engine uses.

    python research/experiments.py dev lhende khumbu      # compare designs, Apr - Dec 2023 (reference 2023)
    python research/experiments.py audit lhende khumbu    # frozen design, 2024 - 2025 (reference 2023)
"""

from __future__ import annotations

import json
import sys
import warnings
from dataclasses import dataclass, replace

import common as C
import numpy as np
from scipy import ndimage

from himsat.detect.profiles import match_quality, shift_curves, unit_slip
from himsat.detect.slip_series import (
    join_versions,
    merge_looks,
    remove_common_mode,
    shared_mode_scores,
)
from himsat.risk.sequential import (
    ConformalSR,
    budget_threshold,
    network_thresholds,
    poisson_interval,
    short_average,
    slope_scores,
)

warnings.simplefilter("ignore", RuntimeWarning)
BUDGETS = (2, 5, 10, 20)


@dataclass(frozen=True)
class Design:
    size: int = 3  # slope unit = size x 300 m
    modes: int = 3  # scene-wide patterns removed
    passes: int = 3  # length of the short average
    spread: bool = True  # divide by each slope's own past spread
    window: float = 730.0  # days of own history
    min_images: int = 12  # per track before a slope is scored
    level: bool = False  # join archive versions (Amendment 1)
    min_match: float = 0.5  # with ``level``: drop images whose match falls below this share of the usual


class Scene:
    """Quiet series of one area and everything an injection needs."""

    def __init__(self, name: str, ref: int | str, until: str, g: Design, heldout: bool = False,
                 since: str | dict[str, str] = "2022-08-01"):
        self.g = g
        self.area = C.load(name, heldout=heldout, ref=ref, kind="P")
        a = self.area
        self.watch = (a.elev >= C.WATCH_MIN_ELEV[name]) & (a.slope >= 20)
        self.tracks, self.breaks = [], {}
        for tr in a.tracks:
            start = since[tr.name] if isinstance(since, dict) else since
            if start is None:
                continue
            k = (tr.day < C.day(until)) & (tr.day >= C.day(start))
            if k.sum() < 25:
                continue
            tr = replace(tr, day=tr.day[k], sums=tr.sums[k], n=tr.n[k], sat=tr.sat[k])
            y = np.stack([unit_slip(p, n, g.size) for p, n in zip(tr.sums, tr.n, strict=True)])
            v = remove_common_mode(y, np.where(np.isfinite(y), 0.3, np.nan), tr.pe, tr.pn, a.elev)
            cm = y - v
            v[:, ~(self.watch & tr.visible)] = np.nan
            spent, widen = np.zeros(len(v), bool), np.ones(len(v))
            if g.level:
                m = np.array([match_quality(p, n, self.watch) for p, n in zip(tr.sums, tr.n, strict=True)])
                w, spent, widen, br = join_versions(v, m, tr.sat, g.min_match)
                self.breaks[tr.name] = [C.date(tr.day[i]) for i in br]
                cm, v = cm + (v - np.where(np.isfinite(w), w, v)), w
            self.tracks.append((tr, cm, v, spent, widen))
        self.looks = self.score([t[2] for t in self.tracks])
        self.day, self.z = self.looks["day"], self.looks["z"].reshape(len(self.looks["day"]), -1)
        self.ncol = self.watch.shape[1]

    def score(self, vs: list[np.ndarray], only: np.ndarray | None = None) -> dict:
        per: dict[str, list] = {}
        if not hasattr(self, "patterns"):
            self.patterns = [{} for _ in self.tracks]  # the patterns come from the quiet series: the same for every injection
        for (tr, _, quiet, spent, widen), v, cache in zip(self.tracks, vs, self.patterns, strict=True):
            res, sd = shared_mode_scores(v, tr.day, modes=self.g.modes, window=self.g.window, min_n=self.g.min_images,
                                         basis_from=quiet, only=only, cache=cache)
            res[spent] = np.nan
            per.setdefault(tr.name, []).append((tr.day, res, sd * widen[:, None, None]))
        return merge_looks(per)

    def injected(self, slip_of, where: np.ndarray, only: np.ndarray | None = None) -> np.ndarray:
        """Scores if the cells in ``where`` had also moved by ``slip_of(days)`` metres."""
        return self.changed(slip_of, where, only, lambda p, s: shift_curves(p, s), unit_slip, 1.0)

    def changed(self, amount_of, where: np.ndarray, only: np.ndarray | None, change, unit, factor: float) -> np.ndarray:
        """Scores after ``change`` was applied to the curves of the cells in ``where``. Only the units that contain such a
        cell are measured again; all others keep their quiet value."""
        h = self.g.size
        rows, cols = np.flatnonzero(where.any(1)), np.flatnonzero(where.any(0))
        w = np.s_[max(rows[0] - 2 * h, 0):rows[-1] + 2 * h + 1, max(cols[0] - 2 * h, 0):cols[-1] + 2 * h + 1]
        near = ndimage.binary_dilation(where, np.ones((h + h % 2 + 1, h + h % 2 + 1)))[w]
        vs = []
        for tr, cm, quiet, *_ in self.tracks:
            v = quiet.copy()
            for t, s in enumerate(amount_of(tr.day)):
                if s:
                    p = tr.sums[t][w].copy()
                    p[where[w]] = change(p[where[w]], s)
                    new = factor * unit(p, tr.n[t][w], h) - cm[t][w]
                    v[t][w] = np.where(near, np.where(np.isfinite(quiet[t][w]), new, np.nan), quiet[t][w])
            vs.append(v)
        return self.score(vs, only)["z"].reshape(len(self.day), -1)

    def level(self, z: np.ndarray) -> np.ndarray:
        return slope_scores(z, self.g.passes) if self.g.spread else short_average(z, self.g.passes)

    def period(self, start: str, end: str) -> dict:
        i0, i1 = np.searchsorted(self.day, [C.day(start), C.day(end)])
        years = (C.day(end) - C.day(start)) / 365.25
        seen = np.isfinite(self.z[i0:i1]).sum(0)
        units = seen >= 8 * years
        return {"i0": i0, "i1": i1, "years": years, "units": units, "passes_per_year": (i1 - i0) / years,
                "looks_per_year": float(seen[units].mean()) / years}


def clusters(alarms: list, days: np.ndarray, ncol: int, cells: int = 3, gap: float = 60.0) -> int:
    """Alarm episodes a duty officer would see: neighbouring units within 60 days count once."""
    groups: list[list[tuple[float, int, int]]] = []
    for t, h in alarms:
        p = (days[t], h // ncol, h % ncol)
        near = [g for g in groups if any(p[0] - q[0] <= gap and abs(p[1] - q[1]) <= cells and abs(p[2] - q[2]) <= cells for q in g)]
        groups = [g for g in groups if g not in near] + [[p] + [q for g in near for q in g]]
    return len(groups)


def slow_rule(z: np.ndarray, p: dict, budget: float) -> list:
    """Comparator: each slope's own ranks accumulated by a Shiryaev-Roberts e-detector."""
    d, b = ConformalSR(z.shape[1], min_history=20), budget_threshold(int(p["units"].sum()), p["looks_per_year"], budget)
    out = []
    for t, s in enumerate(z[:p["i1"]]):
        if t == p["i0"]:
            d.m[:] = 0
        hit = np.flatnonzero(d.update(s) >= b)
        out += [(t, int(h)) for h in hit if t >= p["i0"]]
        d.reset(hit)
    return out


def block_interval(days: np.ndarray, alarm: np.ndarray, start: float, end: float, block: float = 60.0, draws: int = 4000) -> list[float]:
    """95 % interval of alarm passes per year that respects their clustering: bootstrap of ``block``-day pieces."""
    edges = np.arange(start, end, block)
    count = np.array([alarm[(days >= a) & (days < min(a + block, end))].sum() for a in edges])
    pick = np.random.default_rng(0).integers(0, len(count), (draws, len(count)))
    return [round(float(v), 2) for v in np.percentile(count[pick].sum(1), [2.5, 97.5]) / ((end - start) / 365.25)]


def false_alarms(sc: Scene, start: str, end: str, budgets=BUDGETS) -> list[dict]:
    p = sc.period(start, end)
    z = np.where(p["units"], sc.z, np.nan)
    lv, rows = sc.level(z), []

    def row(rule, budget, al):
        n, e = len({t for t, _ in al}), clusters(al, sc.day, sc.ncol)
        return {"rule": rule, "budget": budget, "alarm_passes": n, "episodes": e, "passes_per_year": round(n / p["years"], 2),
                "ci": [round(v, 2) for v in poisson_interval(n, p["years"])], "episodes_per_year": round(e / p["years"], 2)}

    for f in budgets:
        thr = network_thresholds(lv, p["passes_per_year"], f)
        t, h = np.nonzero(lv[p["i0"]:p["i1"]] > thr[p["i0"]:p["i1"], None])
        r = row("network maximum", f, [(int(a) + p["i0"], int(b)) for a, b in zip(t, h, strict=True)])
        day, hit = sc.day[p["i0"]:p["i1"]], np.isin(np.arange(p["i1"] - p["i0"]), t)
        r["ci_60_day_blocks"] = block_interval(day, hit, C.day(start), C.day(end))
        r["alarm_passes_by_year"] = {str(y): int(hit[(day >= C.day(f"{y}-01-01")) & (day < C.day(f"{y + 1}-01-01"))].sum())
                                     for y in range(int(start[:4]), int(C.date(C.day(end) - 1)[:4]) + 1)}
        rows.append(r)
        rows.append(row("own-history SR", f, slow_rule(z, p, f)))
    t, h = np.nonzero(z[p["i0"]:p["i1"]] >= 3)
    rows.append({"rule": "z >= 3", "budget": None, "slope_passes_per_year": round(len(t) / p["years"]),
                 "share_of_passes": round(len(set(t.tolist())) / (p["i1"] - p["i0"]), 3)})
    return rows


def accelerating(tf: float, duration: float, total: float):
    """Inverse-velocity slip (Fukuzono, alpha = 2) that starts ``duration`` days before failure ``tf`` and
    reaches ``total`` metres two days before it."""
    def f(days: np.ndarray) -> np.ndarray:
        left = np.clip(tf - days, 2.0, duration)
        return np.where((days < tf) & (days > tf - duration), total * np.log(duration / left) / np.log(duration / 2.0), 0.0)
    return f


def response(slip: float) -> float:
    """Share of the true slip of an isolated 900 m patch that the estimator reports (exp_response.py, Lhende track 19)."""
    r = json.loads((C.ROOT / "research" / "results" / "response.json").read_text())
    return float(np.interp(abs(slip), [1.0, 4.0], [r["R19_1.0"]["warped"][1], r["R19_4.0"]["warped"][1]]))


def detection(sc: Scene, start: str, end: str, failures: list[str], slips, budgets=(5,), duration=48.0, patch=3,
              slow: bool = False, respond=response) -> list[dict]:
    """Share of injected slopes that alarm before failure. Thresholds come from the quiet network."""
    p = sc.period(start, end)
    z = np.where(p["units"], sc.z, np.nan)
    thr = {f: network_thresholds(sc.level(z), p["passes_per_year"], f) for f in budgets}
    rows, shp, step = [], sc.watch.shape, sc.g.size + patch + 1
    for total in slips:
        seen = total * respond(total)  # what the images would show of ``total`` metres of true slip
        lead: dict = {("network", f): [] for f in budgets} | ({("slow", f): [] for f in budgets} if slow else {})
        for j, tf in enumerate(failures):
            t1, where, centres = C.day(tf), np.zeros(shp, bool), []
            for r in range(2 + j % step, shp[0] - patch - 1, step):
                for c in range(2 + (3 * j) % step, shp[1] - patch - 1, step):
                    h = (r + patch // 2) * shp[1] + c + patch // 2
                    if p["units"][h]:
                        where[r:r + patch, c:c + patch] = True
                        centres.append(h)
            zi = sc.injected(accelerating(t1, duration, seen), where) if total else sc.z
            zi = zi[:, centres]
            k = np.flatnonzero((sc.day >= t1 - duration) & (sc.day < t1))
            left = t1 - sc.day[k]
            lv = sc.level(zi)[k]
            for f in budgets:
                hit = lv > thr[f][k, None]
                lead[("network", f)] += np.where(hit.any(0), left[hit.argmax(0)], np.nan).tolist()
                if slow:
                    q = {**p, "i0": int(k[0]), "i1": int(k[-1]) + 1}
                    first: dict = {}
                    for t, h in slow_rule(zi, q, f):
                        first.setdefault(h, t1 - sc.day[t])
                    lead[("slow", f)] += [first.get(h, np.nan) for h in range(len(centres))]
        for (rule, f), v in lead.items():
            v = np.array(v)
            rows.append({"rule": rule, "budget": f, "slip_m": total, "duration_d": duration, "patch_m": patch * 300, "n": len(v),
                         "found": round(float(np.isfinite(v).mean()), 3), "found_7d": round(float((v >= 7).mean()), 3),
                         "found_14d": round(float((v >= 14).mean()), 3),
                         "median_lead_d": round(float(np.nanmedian(v)), 1) if np.isfinite(v).any() else None})
    return rows


DEV = ("2023-04-01", "2024-01-01")
DEV_FAILURES = ["2023-07-10", "2023-10-01", "2023-12-20"]
AUDIT = ("2024-01-01", "2026-01-01")


def dev(*names: str) -> None:
    g = Design()
    designs = {"base": g, "2 patterns": replace(g, modes=2), "5 patterns": replace(g, modes=5), "2 passes": replace(g, passes=2),
               "4 passes": replace(g, passes=4), "600 m": replace(g, size=2), "1500 m": replace(g, size=5),
               "no spread": replace(g, spread=False)}
    for name in names:
        out = {}
        for label, g in designs.items():
            sc = Scene(name, 2023, DEV[1], g)
            fa, de = false_alarms(sc, *DEV), detection(sc, *DEV, DEV_FAILURES, (0.0, 1.0, 2.0, 4.0), slow=label == "base")
            out[label] = {"false_alarms": fa, "detection": de}
            net = {r["budget"]: r["alarm_passes"] for r in fa if r["rule"] == "network maximum"}
            print(f"{name:8}{label:11} sd {np.nanmedian(sc.looks['sd'][:, sc.watch]):.2f} alarm passes in 0.75 yr {net} |",
                  "  ".join(f"{r['rule'][:3]} {r['slip_m']:g}m {r['found']:.2f}/{r['found_7d']:.2f}" for r in de), flush=True)
            if label == "base":
                print("    ", [r for r in fa if r["rule"] != "network maximum"], flush=True)
        C.save_json(out, f"dev_{name}")


def audit(*names: str) -> None:
    for name in names:
        rows = false_alarms(Scene(name, 2023, AUDIT[1], Design()), *AUDIT, budgets=(0.5, 1, 2, 5, 10, 20, 40))
        for r in rows:
            print(name, json.dumps(r), flush=True)
        (C.ROOT / "research" / "results").mkdir(exist_ok=True)
        C.save_json(rows, f"audit_{name}")


def audit_ref(name: str, ref: str, start: str, end: str) -> None:
    """The audit of one year with another reference, e.g. the previous year, as the live layer does it."""
    rows = [r for r in false_alarms(Scene(name, int(ref), end, Design()), start, end) if r["rule"] == "network maximum"]
    print(name, ref, [(r["budget"], r["alarm_passes"], r["passes_per_year"]) for r in rows], flush=True)
    C.save_json(rows, f"audit_{name}_{start[:4]}_ref{ref}")


def across(name: str = "lhende") -> None:
    """Does levelling keep the alarm budget across a known archive change? Development years, reference 2021."""
    for level in (False, True):
        sc = Scene(name, 2021, "2024-01-01", replace(Design(), level=level), since="2020-11-01")
        print("levelled" if level else "as is", sc.breaks)
        for a, b in (("2021-12-01", "2022-07-01"), ("2022-07-01", "2022-11-01"), ("2022-11-01", "2024-01-01")):
            print("  ", a, b, [(r["budget"], r["alarm_passes"], r["passes_per_year"]) for r in false_alarms(sc, a, b) if r["rule"] == "network maximum"], flush=True)


if __name__ == "__main__":
    {"dev": dev, "audit": audit, "audit_ref": audit_ref, "across": across}[sys.argv[1]](*sys.argv[2:])

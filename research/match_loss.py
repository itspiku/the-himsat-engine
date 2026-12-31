"""Second measure: does a slope stop looking like itself? Same pipeline and alarm rule as the slip measure.

The height of the best match between an image and the reference falls when the surface changes: rockfall and
debris, opening cracks, motion that differs inside the unit, or motion too fast to follow. Snow and melt do the
same, but to whole height bands and aspects at once, so that part is fitted and removed for every pass.

    python research/match_loss.py dev      # Apr - Dec 2023: false alarms and simulated surface change
    python research/match_loss.py audit    # 2024 - 2025
"""

from __future__ import annotations

import sys
from dataclasses import replace

import common as C
import experiments as X
import numpy as np
from scipy import ndimage

from himsat.detect.profiles import MIN_CHIPS, match_quality
from himsat.detect.slip_series import join_versions, nmad

SCALE = 20.0  # scatter of a unit's match is ~0.02; times 20 it has the size of the slip scatter in metres
FIRST = 12  # images that define each unit's usual match


def unit_match(prof: np.ndarray, n: np.ndarray, size: int = 3) -> np.ndarray:
    """Height of the peak of the summed curve of every unit."""
    k = np.ones(size)
    p = ndimage.convolve1d(ndimage.convolve1d(prof, k, 0, mode="constant"), k, 1, mode="constant")
    c = np.round(ndimage.convolve1d(ndimage.convolve1d(n, k, 0, mode="constant"), k, 1, mode="constant"))
    return np.where(c >= MIN_CHIPS, p.max(-1) / np.maximum(c, 1), np.nan)


def remove_snow_pattern(v: np.ndarray, tr: C.Track, elev: np.ndarray, sat: np.ndarray) -> np.ndarray:
    """Subtract what depends on height and facing direction in each pass (robust fit over all units)."""
    out = np.full_like(v, np.nan)
    h = (elev - np.nanmean(elev)) / 1000.0
    x = np.stack([np.ones_like(h), h, h**2, h**3, tr.pe, tr.pn, h * tr.pe, h * tr.pn], -1)
    for s in np.unique(sat):
        i = np.flatnonzero(sat == s)
        usual = np.nanmedian(v[i[:FIRST]], axis=0)
        for t in i:
            d = v[t] - usual
            ok = np.isfinite(d)
            if ok.sum() < 50:
                continue
            a, b, w = x[ok], d[ok], np.ones(ok.sum())
            for _ in range(8):
                c = np.linalg.lstsq(a * w[:, None], b * w, rcond=None)[0]
                r = b - a @ c
                w = np.sqrt(np.minimum(1.0, 1.5 * nmad(r) / np.maximum(np.abs(r), 1e-9)))
            out[t] = d - x @ c
    return out


class LossScene(X.Scene):
    """:class:`experiments.Scene` with the loss of match (x 20, positive = worse) in place of slip."""

    def __init__(self, name: str, ref: int | str, until: str, g: X.Design, heldout: bool = False, since="2022-08-01"):
        self.g, self.area = g, C.load(name, heldout=heldout, ref=ref, kind="P")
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
            y = -SCALE * np.stack([unit_match(p, n, g.size) for p, n in zip(tr.sums, tr.n, strict=True)])
            y[:, ~self.watch] = np.nan
            v = remove_snow_pattern(y, tr, a.elev, tr.sat)
            spent, widen = np.zeros(len(v), bool), np.ones(len(v))
            if g.level:
                m = np.array([match_quality(p, n, self.watch) for p, n in zip(tr.sums, tr.n, strict=True)])
                v, spent, widen, br = join_versions(v, m, tr.sat, g.min_match)
                self.breaks[tr.name] = [C.date(tr.day[i]) for i in br]
            self.tracks.append((tr, y - v, v, spent, widen))
        self.looks = self.score([t[2] for t in self.tracks])
        self.day, self.z = self.looks["day"], self.looks["z"].reshape(len(self.looks["day"]), -1)
        self.ncol = self.watch.shape[1]

    def injected(self, share_of, where: np.ndarray, only: np.ndarray | None = None) -> np.ndarray:
        """Scores if ``share_of(days)`` of the ground in ``where`` had turned into something else."""
        vs = []
        for tr, cm, quiet, *_ in self.tracks:
            v = quiet.copy()
            for t, s in enumerate(share_of(tr.day)):
                if s:
                    p = tr.sums[t].copy()
                    p[where] *= 1.0 - min(s, 1.0)
                    v[t] = np.where(np.isfinite(quiet[t]), -SCALE * unit_match(p, tr.n[t], self.g.size) - cm[t], np.nan)
            vs.append(v)
        return self.score(vs, only)["z"].reshape(len(self.day), -1)


def main(what: str) -> None:
    out = {}
    a, b = ("2023-04-01", "2024-01-01") if what == "dev" else ("2024-01-01", "2026-01-01")
    for name in ("lhende", "khumbu"):
        sc = LossScene(name, 2023, b, X.Design())
        rows = [r for r in X.false_alarms(sc, a, b) if r["rule"] == "network maximum"]
        for r in rows:
            print(name, r, flush=True)
        out[name] = {"false_alarms": rows}
        if what == "dev":
            det = X.detection(sc, a, b, ["2023-08-26", "2023-10-20", "2023-12-15"], (0.0, 0.05, 0.1, 0.2, 0.3, 0.5),
                              respond=lambda s: 1.0)
            for r in det:
                r["share_changed"] = r.pop("slip_m")
                print("  ", name, "changed", r["share_changed"], "found", r["found"], "7 d", r["found_7d"], "14 d", r["found_14d"], "n", r["n"], flush=True)
            out[name]["detection"] = det
    C.save_json(out, f"match_loss_{what}")


if __name__ == "__main__":
    main(sys.argv[1])

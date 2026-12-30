"""Shared analysis code: slip sums → corrected slip series → causal scores → evidence.

Held-out data are protected: :func:`load` drops everything after the development cut-off unless the
protocol file ``research/PROTOCOL.md`` exists (it is committed before the first held-out run).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from himsat.detect import slip as S
from himsat.detect.slip_series import (  # noqa: F401  (re-exported for the experiments)
    KEEP,
    causal_residual,
    merge_looks,
    nmad,
    remove_common_mode,
    shared_mode_scores,
    solve_series,
)

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "research"
PROTOCOL = ROOT / "research" / "PROTOCOL.md"
# last day (exclusive) that may be used for development; None = the whole area is held out
DEV_END = {"smoke": "2026-01-01", "lhende": "2026-01-01", "khumbu": "2026-01-01"}


# lowest watched ground: steep rock and ice above the valleys
WATCH_MIN_ELEV = {"smoke": 3300, "lhende": 3300, "khumbu": 3300, "chamoli": 3300, "blatten": 2000, "scerscen": 2000, "brienz": 1000}


def day(s: str) -> float:
    return datetime.fromisoformat(s).replace(tzinfo=UTC).timestamp() / 86400


def date(d: float) -> str:
    return datetime.fromtimestamp(d * 86400, UTC).strftime("%Y-%m-%d")


@dataclass
class Track:
    name: str
    pol: str
    day: np.ndarray
    sums: np.ndarray  # (time, sum, row, col)
    pe: np.ndarray  # cell-mean apparent shift per metre of slip
    pn: np.ndarray
    n: np.ndarray | None = None  # chips per cell (correlation curves only)


@dataclass
class Area:
    name: str
    tracks: list[Track]
    elev: np.ndarray
    slope: np.ndarray
    aspect: np.ndarray
    meta: dict

    def rowcol(self, lon: float, lat: float) -> tuple[int, int]:
        from himsat.geo.grid import Grid

        g = Grid(**self.meta["grid"])
        r, c = g.lonlat_rowcol(lon, lat)
        k = int(self.meta["cell_m"] / g.res)
        return r // k, c // k


def load(name: str, heldout: bool = False, ref: int | str | None = None, kind: str = "R") -> Area:
    """``ref``: sums measured against one reference year (fixed_sums.py) instead of the moving reference.

    ``kind``: "R" least-squares sums, "P" correlation curves (profile_sums.py)."""
    d = DATA / name
    meta = json.loads((d / "meta.json").read_text())
    st = np.load(d / "static.npz")
    aspect = np.degrees(np.arctan2(st["asp_e"], st["asp_n"])) % 360
    if heldout and not PROTOCOL.exists():
        raise PermissionError("held-out data stay closed until research/PROTOCOL.md is committed")
    cut = np.inf if heldout else day(DEV_END[name])  # KeyError = area is entirely held out
    tracks = []
    for t in meta["tracks"]:
        path = (d / f"ref{ref}" if ref else d) / f"{kind}{t['orbit']:03d}_{t['pol']}.npz"
        if not path.exists():
            continue
        z = np.load(path)
        k = z["day"] < cut
        pe, pn = S.slip_sensitivity(st["slope"], aspect, t["incidence"], S.LOOK_AZIMUTH[t["state"]])
        tracks.append(Track(f"R{t['orbit']:03d}", t["pol"], z["day"][k], z["sums" if kind == "R" else "prof"][k], pe, pn,
                            z["n"][k] if kind == "P" else None))
    return Area(name, tracks, st["elev"], st["slope"], aspect, meta)

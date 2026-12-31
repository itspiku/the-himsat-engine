"""New lakes behind blocked rivers, seen by radar through cloud.

A dammed river can only fill the terrain behind the dam up to one level. All lakes that could form are therefore known in
advance: for points along every river and for several dam heights, the ground that drains to that point and lies below the
water level. Each radar pass is then tested against this list instead of being searched for dark patches of any shape. Water
turns ground dark in radar images, but so do wet snow, shadow and speckle; those do not fill a valley to a level.

The score of one possible lake is a single number in dB: how much more its ground darkened than the slopes around it, for the
least darkened 30 % left out. Ground that was dark before (radar shadow, existing water) cannot be tested and is counted as
blind, never as dry.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass

import numpy as np
from scipy import ndimage

HEIGHTS_M = (10.0, 15.0, 22.0, 33.0, 50.0, 75.0)  # water depth at the dam
MIN_CATCHMENT_KM2 = 5.0
MIN_AREA_M2 = 45_000.0  # 50 cells of 30 m
MAX_AREA_M2 = 10_000_000.0
RING_CELLS = 4  # slopes around the lake that serve as its reference
OUTLET_STEP = 3  # one dam position per this many river cells
MIN_BEFORE_DB = -16.0  # darker ground than this could not become visibly darker
MIN_TESTABLE = 0.6  # share of a lake's cells that must be testable
FILLED = 0.7  # share of the lake that must have darkened by at least the score
_STEPS = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))


def drainage(dem: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Filled terrain, the cell each cell drains to (−1 at the edge) and the number of cells that drain through it.

    Priority flood (Barnes et al. 2014): pits are filled to their outlet, so every cell drains to the edge of the area.
    """
    h, w = dem.shape
    z = np.where(np.isfinite(dem), dem, np.nanmax(dem)).astype("float64")
    pad = np.full((h + 2, w + 2), -np.inf)
    pad[1:-1, 1:-1] = z
    flat, width = pad.ravel().tolist(), w + 2
    done = np.ones((h + 2, w + 2), bool)
    done[1:-1, 1:-1] = False
    seen = done.ravel().tolist()
    to = [-1] * len(flat)
    heap, order = [], []
    edge = np.zeros((h + 2, w + 2), bool)
    edge[1, 1:-1] = edge[-2, 1:-1] = edge[1:-1, 1] = edge[1:-1, -2] = True
    for i in np.flatnonzero(edge.ravel()).tolist():
        heap.append((flat[i], i))
        seen[i] = True
    heapq.heapify(heap)
    steps = [dr * width + dc for dr, dc in _STEPS]
    while heap:
        level, i = heapq.heappop(heap)
        order.append(i)
        for s in steps:
            j = i + s
            if not seen[j]:
                seen[j] = True
                to[j] = i
                if flat[j] < level:
                    flat[j] = level
                heapq.heappush(heap, (flat[j], j))
    count = [1] * len(flat)
    for i in reversed(order):
        if to[i] >= 0:
            count[to[i]] += count[i]

    def inner(a: list, dtype: str) -> np.ndarray:
        return np.array(a, dtype).reshape(h + 2, w + 2)[1:-1, 1:-1]

    t = inner(to, "int64")
    target = np.where(t >= 0, (t // width - 1) * w + (t % width - 1), -1)
    return inner(flat, "float64"), target, inner(count, "int64")


@dataclass
class PossibleLakes:
    """Every lake that could form behind a blocked river. Cells are flat indices into the grid; lake k owns
    ``cells[start[k]:start[k + 1]]`` and its surroundings ``ring[ring_start[k]:ring_start[k + 1]]``."""

    shape: tuple[int, int]
    res: float
    outlet: np.ndarray
    height: np.ndarray
    level: np.ndarray
    start: np.ndarray
    cells: np.ndarray
    ring_start: np.ndarray
    ring: np.ndarray

    def __len__(self) -> int:
        return len(self.outlet)

    def of(self, k: int) -> np.ndarray:
        return self.cells[self.start[k]:self.start[k + 1]]

    def mask(self, k: int) -> np.ndarray:
        m = np.zeros(self.shape, bool)
        m.ravel()[self.of(k)] = True
        return m


def possible_lakes(dem: np.ndarray, res: float, heights: tuple[float, ...] = HEIGHTS_M) -> PossibleLakes:
    filled, target, count = drainage(dem)
    h, w = dem.shape
    zf, to = filled.ravel(), target.ravel()
    by_target = np.argsort(to, kind="stable")
    first = np.searchsorted(to[by_target], np.arange(h * w + 1))
    river = count.ravel() * res**2 >= MIN_CATCHMENT_KM2 * 1e6
    # distance (cells) to the edge along the river, to place dams at even steps
    hops = np.full(h * w, -1, "int64")
    idx = np.flatnonzero(river)
    for i in idx[np.argsort(-count.ravel()[idx], kind="stable")]:  # downstream cells drain more: they come first
        hops[i] = hops[to[i]] + 1 if to[i] >= 0 and hops[to[i]] >= 0 else 0
    min_n, max_n = int(np.ceil(MIN_AREA_M2 / res**2)), int(MAX_AREA_M2 / res**2)
    out: dict[str, list] = {k: [] for k in ("outlet", "height", "level", "cells", "ring")}
    for p in idx[hops[idx] % OUTLET_STEP == 0]:
        top, found, front = zf[p] + max(heights), [np.array([p])], np.array([p])
        total = 1
        while len(front) and total <= max_n:
            a, n = first[front], first[front + 1] - first[front]
            if not n.sum():
                break
            up = by_target[np.repeat(a - np.concatenate(([0], np.cumsum(n)[:-1])), n) + np.arange(n.sum())]
            front = up[zf[up] < top]
            found.append(front)
            total += len(front)
        lake = np.concatenate(found)
        z = zf[lake]
        last = 0
        for dz in heights:
            part = lake[z < zf[p] + dz]
            if len(part) < min_n or len(part) > max_n or len(part) == last:
                continue
            last = len(part)
            r, c = part // w, part % w
            r0, c0 = max(r.min() - RING_CELLS, 0), max(c.min() - RING_CELLS, 0)
            box = np.zeros((min(r.max() + RING_CELLS + 1, h) - r0, min(c.max() + RING_CELLS + 1, w) - c0), bool)
            box[r - r0, c - c0] = True
            rr, rc = np.nonzero(ndimage.binary_dilation(box, np.ones((3, 3), bool), iterations=RING_CELLS) & ~box)
            around = (rr + r0) * w + rc + c0
            around = around[zf[around] >= zf[p] + dz]  # above the water only, not the river below the dam
            for key, v in (("outlet", p), ("height", dz), ("level", zf[p] + dz), ("cells", part.astype("int32")),
                           ("ring", around.astype("int32"))):
                out[key].append(v)

    def join(parts: list[np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
        return np.concatenate(([0], np.cumsum([len(x) for x in parts]))).astype("int64"), (
            np.concatenate(parts) if parts else np.zeros(0, "int32"))

    start, cells = join(out["cells"])
    ring_start, ring = join(out["ring"])
    return PossibleLakes((h, w), res, np.array(out["outlet"], "int64"), np.array(out["height"], "float32"),
                         np.array(out["level"], "float32"), start, cells, ring_start, ring)


@dataclass
class NewLake:
    index: int
    score_db: float  # darkening of the lake beyond that of the slopes around it, for 70 % of its cells
    area_m2: float
    level_m: float
    depth_m: float
    testable: float


def _mean(values: np.ndarray, start: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Mean of the finite values and their number, per group."""
    ok = np.isfinite(values)
    total = np.concatenate(([0.0], np.cumsum(np.where(ok, values, 0.0), dtype="float64")))
    n = np.concatenate(([0], np.cumsum(ok)))
    count = n[start[1:]] - n[start[:-1]]
    with np.errstate(invalid="ignore", divide="ignore"):
        return (total[start[1:]] - total[start[:-1]]) / count, count


def score(lakes: PossibleLakes, before_db: np.ndarray, now_db: np.ndarray, floor_db: float = 1.0) -> tuple[np.ndarray, np.ndarray]:
    """Score (dB) of every possible lake, NaN where it cannot be tested, and the share of its cells that can be.

    A lake that is not darker by ``floor_db`` on average scores 0, which saves the exact work for almost all of them.
    """
    change = np.where(np.isfinite(before_db) & np.isfinite(now_db) & (before_db > MIN_BEFORE_DB), now_db - before_db, np.nan).ravel()
    inside = change[lakes.cells]
    mean_in, n_in = _mean(inside, lakes.start)
    around = change[lakes.ring]
    mean_out, n_out = _mean(around, lakes.ring_start)
    testable = n_in / np.maximum(np.diff(lakes.start), 1)
    out = np.where((testable >= MIN_TESTABLE) & (n_out >= 20), 0.0, np.nan)
    for k in np.flatnonzero(np.isfinite(out) & (mean_out - mean_in > floor_db)):
        v = inside[lakes.start[k]:lakes.start[k + 1]]
        out[k] = max(0.0, mean_out[k] - np.quantile(v[np.isfinite(v)], FILLED))
    return out, testable


def find(lakes: PossibleLakes, before_db: np.ndarray, now_db: np.ndarray, limit_db: float) -> list[NewLake]:
    """New lakes in this pass, the clearest first. Of overlapping candidates only the best remains."""
    s, testable = score(lakes, before_db, now_db)
    taken = np.zeros(int(np.prod(lakes.shape)), bool)
    found = []
    size = np.diff(lakes.start)
    hits = np.flatnonzero(np.nan_to_num(s) >= limit_db)
    # rank by the darkening summed over the lake, so a full lake is preferred to its deepest corner
    for k in hits[np.argsort(-(s[hits] * np.sqrt(size[hits])), kind="stable")]:
        cells = lakes.of(k)
        if taken[cells].any():
            continue
        taken[cells] = True
        found.append(NewLake(int(k), float(s[k]), float(size[k] * lakes.res**2), float(lakes.level[k]),
                             float(lakes.height[k]), float(testable[k])))
    return found

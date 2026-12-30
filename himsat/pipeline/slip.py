"""Live slope monitoring: slip tracking and sequential evidence for every steep slope of an AOI.

One update does the following:

1. fetch Sentinel-1 images not seen before (the first run also fetches the history),
2. turn each new image into slip sums against the mean image of the last complete calendar year,
3. rebuild every slope's score series and evidence from the stored sums.

One reference serves the whole history, because the archive changed its geocoding over the years and a
reference that mixes versions reports false slips. The reference moves on every January, when all sums are
rebuilt from the images on disk.

Step 3 recomputes from the start on purpose. It takes seconds, needs no hidden detector state, and lets
anyone reproduce an alarm from the stored files.
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import Resampling
from scipy import ndimage
from shapely.geometry import shape

from himsat.config import load_yaml
from himsat.detect import slip as S
from himsat.detect import slip_series as T
from himsat.geo.grid import Grid, to_lonlat
from himsat.ingest.dem import load_dem, slope_aspect
from himsat.ingest.loader import mosaic, read_to_grid
from himsat.ingest.stac import Acquisition, Catalog, group_acquisitions
from himsat.pipeline.context import AOIContext
from himsat.risk.sequential import ConformalSR, budget_threshold

log = logging.getLogger(__name__)
CELL_PX = 30
SCALE, NODATA = 20.0, -32768  # images are cached as int16 in steps of 0.05 dB


@dataclass(frozen=True)
class SlopeConfig:
    """``slopes`` section of ``config/risk.yaml``."""

    false_alarms_per_year: float = 5.0
    unit_cells: int = 3
    polarisations: tuple[str, ...] = ("VV",)
    min_reference_images: int = 12
    history_days: float = 730.0  # each slope is compared with this much of its own past
    shared_patterns: int = 3  # scene-wide patterns removed from every slope
    not_before: str = "2020-08-01"  # earlier images of the open archive are geocoded inconsistently
    min_sensitivity: float = 0.4

    @classmethod
    def load(cls) -> SlopeConfig:
        raw = dict(load_yaml("risk.yaml").get("slopes") or {})
        if "polarisations" in raw:
            raw["polarisations"] = tuple(raw["polarisations"])
        return cls(**raw)


@dataclass
class SlopeUnit:
    """Current state of one slope unit."""

    row: int
    col: int
    lon: float
    lat: float
    elevation_m: float
    slope_deg: float
    evidence: float  # Shiryaev-Roberts evidence
    threshold: float
    slip_m: float  # displacement beyond the slope's own trend, mean of the last 30 days
    slip_se_m: float
    last_look: datetime
    looks_per_year: float

    @property
    def level(self) -> float:
        """Evidence on a 0..1 log scale; 1 = alarm."""
        return float(np.clip(np.log1p(self.evidence) / np.log1p(self.threshold), 0, 1))

    @property
    def alarm(self) -> bool:
        return self.evidence >= self.threshold


@dataclass
class SlopeResult:
    units: list[SlopeUnit] = field(default_factory=list)
    threshold: float = 0.0
    images_added: int = 0

    @property
    def alarms(self) -> list[SlopeUnit]:
        return [u for u in self.units if u.alarm]


def _days(t: datetime) -> float:
    return t.timestamp() / 86400


class SlopeMonitor:
    def __init__(self, ctx: AOIContext, cfg: SlopeConfig | None = None, catalog: Catalog | None = None):
        self.ctx, self.cfg = ctx, cfg or SlopeConfig.load()
        self.catalog = catalog or ctx.catalog
        self.grid: Grid = ctx.grid
        self.root = ctx.products / "slopes"
        self.labels, self.cells = S.base_labels(self.grid.shape, CELL_PX)
        self._terrain: dict[str, np.ndarray] | None = None

    # -- terrain ---------------------------------------------------------------------------
    @property
    def terrain(self) -> dict[str, np.ndarray]:
        if self._terrain is None:
            dem = load_dem(self.grid, self.catalog)
            slope, aspect = slope_aspect(ndimage.gaussian_filter(dem, 2), self.grid.res)
            a = np.radians(aspect)
            self._terrain = {
                "slope": slope, "aspect": aspect, "use": (slope >= 8) & (slope < 75),
                "stable": (dem < np.median(dem)) & (slope > 2) & (slope < 35),
                "c_elev": self._cell_mean(dem), "c_slope": self._cell_mean(slope),
                "c_aspect": np.degrees(np.arctan2(self._cell_mean(np.sin(a)), self._cell_mean(np.cos(a)))) % 360}
        return self._terrain

    def _cell_mean(self, x: np.ndarray) -> np.ndarray:
        size = self.cells[0] * self.cells[1]
        n = np.maximum(np.bincount(self.labels.ravel(), minlength=size), 1)
        return (np.bincount(self.labels.ravel(), x.ravel().astype("float64"), size) / n).reshape(self.cells)

    # -- images ----------------------------------------------------------------------------
    def _image(self, acq: Acquisition, pol: str) -> np.ndarray | None:
        """Band-passed dB image, from the disk cache when possible."""
        path = self.root / "images" / f"{acq.key}_{pol}.tif"
        if path.exists():
            with rasterio.open(path) as src:
                q = src.read(1)
            db = np.where(q == NODATA, np.nan, q / SCALE).astype("float32")
        else:
            hrefs = [i.assets[pol] for i in acq.items if pol in i.assets]
            if not hrefs:
                return None
            lin = mosaic([read_to_grid(h, self.grid, resampling=Resampling.nearest, catalog=self.catalog, cache=False)
                          for h in hrefs])
            with np.errstate(divide="ignore", invalid="ignore"):
                db = 10 * np.log10(lin)
            db[~np.isfinite(db)] = np.nan
            q = np.where(np.isfinite(db), np.round(np.nan_to_num(db) * SCALE), NODATA).astype("int16")
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".part.tif")
            g = self.grid
            with rasterio.open(tmp, "w", driver="GTiff", width=g.width, height=g.height, count=1, dtype="int16",
                               crs=f"EPSG:{g.epsg}", transform=g.transform, nodata=NODATA, compress="deflate",
                               predictor=2, tiled=True) as dst:
                dst.write(q, 1)
            tmp.replace(path)
        return S.condition(db) if np.isfinite(db).mean() >= 0.3 else None

    def reference(self, history: list[Acquisition], orbit: int | None, pol: str, year: int) -> tuple[S.ReferenceBuilder, set[str]] | None:
        """Mean image of one track over a calendar year, and the acquisitions in it."""
        refs = [h for h in history if h.relative_orbit == orbit and h.datetime.year == year]
        b, used = S.ReferenceBuilder(self.grid.shape), set()
        with ThreadPoolExecutor(self.ctx.settings.io_workers) as ex:
            for k in range(0, len(refs), 8):  # a few at a time: one image is tens of MB
                for h, img in zip(refs[k:k + 8], ex.map(lambda a: self._image(a, pol), refs[k:k + 8]), strict=True):
                    if img is not None:
                        b.add(img)
                        used.add(h.key)
        return (b, used) if b.count >= self.cfg.min_reference_images else None

    def _incidence(self, acq: Acquisition, look: float) -> float:
        w, s, e, n = self.ctx.cfg.bbox
        for i in acq.items:
            geom = i.properties.get("_footprint")
            v = S.incidence_at(shape(geom), (w + e) / 2, (s + n) / 2, look) if geom else None
            if v:
                return v
        return 39.0

    def _sums_path(self, acq: Acquisition, pol: str, year: int) -> Path:
        return self.root / "sums" / f"ref{year}" / f"{acq.key}_{pol}.npz"

    def _add(self, acq: Acquisition, pol: str, year: int, builder: S.ReferenceBuilder, common: S.Reference,
             used: set[str]) -> bool:
        img = self._image(acq, pol)
        if img is None:
            return False
        # an image of the reference year is measured against the others only
        ref = builder.without(img).build(self.grid.res) if acq.key in used else common
        out = self._sums_path(acq, pol, year)
        tr = self.terrain
        look = S.LOOK_AZIMUTH.get(acq.orbit_state or "", 280.5)
        inc = self._incidence(acq, look)
        pe, pn = S.slip_sensitivity(tr["slope"], tr["aspect"], inc, look)
        one = np.zeros(self.grid.shape, dtype=int)
        te, tn, gain = S.solve_shift(S.accumulate(img, ref, pe, pn, tr["stable"], one, (1, 1)))
        img = img + gain * (te * ref.de + tn * ref.dn)
        sums = S.accumulate(img, ref, pe, pn, tr["use"], self.labels, self.cells)
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".part.npz")
        np.savez_compressed(tmp, sums=np.stack([sums[k] for k in T.KEEP]).astype("float32"), day=_days(acq.datetime),
                            orbit=acq.relative_orbit or 0, look=look, incidence=inc, shift=np.array([te, tn, gain]))
        tmp.replace(out)
        return True

    # -- update ----------------------------------------------------------------------------
    def update(self, end: datetime | None = None, since_days: float | None = None,
               progress: Callable[[str], None] | None = None) -> SlopeResult:
        """Process every image not yet summed, then evaluate all slopes as of ``end``."""
        say = progress or (lambda m: log.info(m))
        end = end or datetime.now(UTC)
        year = end.year - 1
        since = end - timedelta(days=since_days or 2 * self.cfg.history_days)
        since = max(since, datetime.fromisoformat(self.cfg.not_before).replace(tzinfo=UTC))
        start = min(since, datetime(year, 1, 1, tzinfo=UTC))
        found: list[Acquisition] = []
        t = start
        while t < end:  # yearly queries stay below the catalogue's item cap
            t2 = min(t + timedelta(days=365), end)
            found += group_acquisitions(self.catalog.search_s1(self.ctx.cfg.bbox, t, t2))
            t = t2
        acqs = sorted({a.key: a for a in found}.values(), key=lambda a: a.datetime)
        res_added = 0
        for orbit in sorted({a.relative_orbit or 0 for a in acqs}):
            track = [a for a in acqs if (a.relative_orbit or 0) == orbit]
            for pol in self.cfg.polarisations:
                todo = [a for a in track if a.datetime >= since and not self._sums_path(a, pol, year).exists()]
                made = self.reference(track, track[0].relative_orbit, pol, year) if todo else None
                if made is None:
                    continue
                common = made[0].build(self.grid.res)
                for k, acq in enumerate(todo, 1):
                    try:
                        res_added += self._add(acq, pol, year, made[0], common, made[1])
                    except Exception as e:  # one unreadable image must not stop monitoring; retried next cycle
                        log.error("slope image %s %s failed: %s", acq.key, pol, e)
                    if k % 20 == 0:
                        say(f"slopes {self.ctx.cfg.id} track {orbit}: {k}/{len(todo)} images")
        res = self.evaluate(end)
        res.images_added = res_added
        return res

    def series(self, end: datetime) -> dict[str, np.ndarray] | None:
        """Standardised score of every slope unit for every pass up to ``end``."""
        groups: dict[tuple[int, str], list] = defaultdict(list)
        for p in sorted((self.root / "sums" / f"ref{end.year - 1}").glob("*.npz")):
            if p.name.endswith(".part.npz"):
                continue
            with np.load(p) as z:
                if float(z["day"]) <= _days(end):
                    groups[(int(z["orbit"]), p.stem.rsplit("_", 1)[-1])].append(
                        (float(z["day"]), z["sums"], float(z["look"]), float(z["incidence"])))
        per: dict[str, list] = defaultdict(list)
        tr = self.terrain
        for (orbit, _pol), rows in groups.items():
            rows.sort(key=lambda r: r[0])
            days = np.array([r[0] for r in rows])
            pe, pn = S.slip_sensitivity(tr["c_slope"], tr["c_aspect"], float(np.median([r[3] for r in rows])), rows[0][2])
            r = T.solve_series(np.stack([r[1] for r in rows]), self.cfg.unit_cells)
            y = T.remove_common_mode(r["slip"], r["se"], pe, pn, tr["c_elev"])
            y[:, np.hypot(pe, pn) < self.cfg.min_sensitivity] = np.nan
            per[f"R{orbit:03d}"].append((days, *T.shared_mode_scores(y, days, modes=self.cfg.shared_patterns, window=self.cfg.history_days)))
        if not per:
            return None
        out = T.merge_looks(per)
        watch = (tr["c_elev"] >= self.ctx.cfg.watch_min_elevation_m) & (tr["c_slope"] >= self.ctx.cfg.watch_min_slope_deg)
        for k in ("z", "slip", "sd"):
            out[k][:, ~watch] = np.nan
        return out

    def evaluate(self, end: datetime) -> SlopeResult:
        lk = self.series(end)
        if lk is None:
            return SlopeResult()
        z, days, now = lk["z"], lk["day"], _days(end)
        year = days > now - 365.25
        n = np.isfinite(z[year]).sum(axis=0)
        units = n >= 10
        if not units.any():
            return SlopeResult()
        b = budget_threshold(int(units.sum()), float(n[units].mean()), self.cfg.false_alarms_per_year)
        det = ConformalSR(z[0].size)
        for s in z:
            det.update(np.where(units, s, np.nan).ravel())
        ev = det.evidence.reshape(units.shape)
        recent = days > now - 30
        with np.errstate(invalid="ignore", divide="ignore"):
            w = np.nan_to_num(1.0 / lk["sd"][recent]**2)
            den = w.sum(axis=0)
            slip = np.where(den > 0, (w * np.nan_to_num(lk["slip"][recent])).sum(axis=0) / den, np.nan)
            se = np.where(den > 0, den**-0.5, np.nan)
        tr, out = self.terrain, []
        for r, c in zip(*np.nonzero(units), strict=True):
            x, y = self.grid.xy((r + 0.5) * CELL_PX - 0.5, (c + 0.5) * CELL_PX - 0.5)
            lon, lat = to_lonlat(float(x), float(y), self.grid.epsg)
            last = days[np.flatnonzero(np.isfinite(z[:, r, c]))[-1]]
            out.append(SlopeUnit(int(r), int(c), float(lon), float(lat), float(tr["c_elev"][r, c]),
                                 float(tr["c_slope"][r, c]), float(ev[r, c]), b, float(slip[r, c]), float(se[r, c]),
                                 datetime.fromtimestamp(last * 86400, UTC), float(n[r, c])))
        return SlopeResult(out, b)

    # -- output ----------------------------------------------------------------------------
    def geojson(self, res: SlopeResult) -> dict:
        """Slope units as squares with their evidence, for the map."""
        size, feats = self.cfg.unit_cells * CELL_PX * self.grid.res, []
        for u in res.units:
            x, y = self.grid.xy((u.row + 0.5) * CELL_PX - 0.5, (u.col + 0.5) * CELL_PX - 0.5)
            h = size / 2
            xs, ys = np.array([-h, h, h, -h, -h]) + float(x), np.array([-h, -h, h, h, -h]) + float(y)
            lon, lat = to_lonlat(xs, ys, self.grid.epsg)
            num = lambda v, k=3: round(v, k) if np.isfinite(v) else None  # noqa: E731
            feats.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [
                [[round(float(a), 5), round(float(b), 5)] for a, b in zip(lon, lat, strict=True)]]},
                "properties": {"level": num(u.level), "alarm": u.alarm, "evidence": num(u.evidence, 1),
                               "slip_m": num(u.slip_m), "slip_se_m": num(u.slip_se_m), "elevation_m": round(u.elevation_m),
                               "slope_deg": round(u.slope_deg), "last_look": u.last_look.isoformat(),
                               "looks_per_year": round(u.looks_per_year)}})
        return {"type": "FeatureCollection", "features": feats,
                "properties": {"aoi": self.ctx.cfg.id, "threshold": round(res.threshold), "units": len(res.units),
                               "false_alarms_per_year": self.cfg.false_alarms_per_year}}

    def save(self, res: SlopeResult) -> Path:
        path = self.root / "latest.geojson"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.geojson(res)), encoding="utf-8")
        tmp.replace(path)
        return path

"""Live slope monitoring: motion and surface change of every steep slope, each with a false-alarm budget.

One update does the following:

1. fetch Sentinel-1 images not seen before (the first run also fetches the history),
2. match each new image to the mean image of the last complete calendar year (stacked correlation curves),
3. rebuild every slope's score series and the network-wide alarm threshold from the stored curves.

The archive changes how it places pixels on the terrain from time to time (a new satellite is enough), and
slopes then appear to jump by metres. Changes are found from the scene as a whole. A reference never mixes
two versions, and each slope is levelled across a change.

Two things are scored from the same curves: where the best match lies (slip) and how good it is (a surface
that stops looking like the reference: debris, cracks, motion too fast to follow).

Step 3 recomputes from the start on purpose. It takes seconds, needs no hidden detector state, and lets
anyone reproduce an alarm from the stored files. Method, audit and tests: ``docs/RESEARCH_LOG.md``,
``research/PROTOCOL.md`` and ``research/PROTOCOL_MATCH.md``.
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
from himsat.detect import profiles as P
from himsat.detect import slip as S
from himsat.detect import slip_series as T
from himsat.geo.grid import Grid, to_lonlat
from himsat.ingest.dem import load_dem, slope_aspect
from himsat.ingest.loader import mosaic, read_to_grid
from himsat.ingest.stac import Acquisition, Catalog, group_acquisitions
from himsat.pipeline.context import AOIContext
from himsat.risk.sequential import network_thresholds, slope_scores

log = logging.getLogger(__name__)
CELL_PX = P.CELL
CURVES = "curves-2"  # raised when the curves change their meaning (2: correct radar path), so that old ones are not mixed in
SCALE, NODATA = 20.0, -32768  # images are cached as int16 in steps of 0.05 dB


@dataclass(frozen=True)
class SlopeConfig:
    """``slopes`` section of ``config/risk.yaml``."""

    false_alarms_per_year: float = 5.0
    unit_cells: int = 3
    polarisations: tuple[str, ...] = ("VV",)
    passes: int = 3  # length of the short average that is tested
    min_reference_images: int = 10
    min_images: int = 12  # per track before a slope is scored
    history_days: float = 730.0  # each slope is compared with this much of its own past
    shared_patterns: int = 3  # scene-wide patterns removed from every slope
    not_before: str = "2022-08-01"  # the open archive changed its geocoding several times before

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
    score: float  # highest network-calibrated score in the last 30 days
    threshold: float  # infinite until enough passes have been seen
    slip_m: float  # displacement beyond the slope's own trend, mean of the last 30 days
    slip_se_m: float
    last_look: datetime
    looks_per_year: float

    alarm: bool = False  # the score was above the threshold of its pass within the last 30 days
    change_score: float = 0.0  # the same three for loss of match
    change_threshold: float = float("inf")
    change_alarm: bool = False

    @property
    def level(self) -> float:
        """The higher of the two scores relative to its alarm threshold, 0..1."""
        if self.alarm or self.change_alarm:
            return 1.0
        return float(np.clip(max(self.score / self.threshold, self.change_score / self.change_threshold), 0, 0.99))


@dataclass
class SlopeResult:
    units: list[SlopeUnit] = field(default_factory=list)
    threshold: float = 0.0
    change_threshold: float = float("inf")
    images_added: int = 0
    version_changes: dict[str, list[str]] = field(default_factory=dict)
    passes: list[dict] = field(default_factory=list)  # every pass of the last year, for the prospective log

    @property
    def alarms(self) -> list[SlopeUnit]:
        return [u for u in self.units if u.alarm or u.change_alarm]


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
        """dB image, from the disk cache when possible."""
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
        return db if np.isfinite(db).mean() >= 0.3 else None

    def reference(self, track: list[Acquisition], pol: str, window: tuple[datetime, datetime]) -> tuple[S.ReferenceBuilder, set[str]] | None:
        """Mean image of one track over ``window``, and the acquisitions in it."""
        refs = [h for h in track if window[0] <= h.datetime < window[1]]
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

    def _folder(self, orbit: int, pol: str, year: int) -> Path:
        return self.root / CURVES / f"ref{year}" / f"R{orbit:03d}_{pol}"

    def _add_track(self, track: list[Acquisition], pol: str, folder: Path, window: tuple[datetime, datetime],
                   since: datetime, say: Callable[[str], None]) -> int:
        """Match every image of one track that has no stored curves yet."""
        todo = [a for a in track if a.datetime >= since and not (folder / f"{a.key}.npz").exists()]
        made = self.reference(track, pol, window) if todo else None
        if made is None:
            return 0
        stack, used = made
        tr, last = self.terrain, track[-1]
        look = S.LOOK_AZIMUTH.get(last.orbit_state or "", 280.5)
        inc = self._incidence(last, look)
        use = tr["use"] & S.radar_visible(tr["slope"], tr["aspect"], inc, look)
        m = P.ProfileMatcher(self.grid, use, tr["stable"], *S.slip_path(tr["slope"], tr["aspect"]))
        common, added = m.reference(stack), 0
        folder.mkdir(parents=True, exist_ok=True)
        for k, acq in enumerate(todo, 1):
            try:
                img = self._image(acq, pol)
                if img is None:
                    continue
                # an image of the reference period is measured against the others only
                ref = m.reference(stack.without(img)) if acq.key in used else common
                prof, n, shift = m.match(*ref, img)
                out = folder / f"{acq.key}.npz"
                tmp = out.with_suffix(".part.npz")
                np.savez_compressed(tmp, satellite=acq.platform or "", prof=prof.astype("float16"), n=n.astype("uint8"), day=_days(acq.datetime), look=look,
                                    incidence=inc, shift=np.array(shift))
                tmp.replace(out)
                added += 1
            except Exception as e:  # one unreadable image must not stop monitoring; retried next cycle
                log.error("slope image %s %s failed: %s", acq.key, pol, e)
            if k % 20 == 0:
                say(f"slopes {self.ctx.cfg.id} track {last.relative_orbit}: {k}/{len(todo)} images")
        return added

    def _positions(self, folder: Path, end: datetime) -> dict | None:
        """Slip of every slope unit on one track up to ``end``, before archive changes are handled."""
        rows = []
        for p in sorted(folder.glob("*.npz")):
            if p.name.endswith(".part.npz"):
                continue
            with np.load(p) as z:
                if float(z["day"]) <= _days(end):
                    prof, n = z["prof"].astype("float32"), z["n"].astype("float32")
                    rows.append((float(z["day"]), P.unit_slip(prof, n, self.cfg.unit_cells), P.match_quality(prof, n, self.watch),
                                 float(z["incidence"]), float(z["look"]), str(z["satellite"]),
                                 P.unit_match(prof, n, self.cfg.unit_cells)))
        if len(rows) < self.cfg.min_images:
            return None
        rows.sort(key=lambda r: r[0])
        tr, y = self.terrain, np.stack([r[1] for r in rows])
        pe, pn = S.slip_path(tr["c_slope"], tr["c_aspect"])
        seen = self.watch & S.radar_visible(tr["c_slope"], tr["c_aspect"], float(np.median([r[3] for r in rows])), rows[0][4])
        y = T.remove_common_mode(y, np.where(np.isfinite(y), 0.3, np.nan), pe, pn, tr["c_elev"])
        y[:, ~seen] = np.nan
        sat = np.array([r[5] for r in rows])
        loss = -P.MATCH_SCALE * np.stack([r[6] for r in rows])
        loss[:, ~seen] = np.nan
        loss = T.remove_height_pattern(loss, pe, pn, tr["c_elev"], sat)
        return {"day": np.array([r[0] for r in rows]), "y": y, "loss": loss, "match": np.array([r[2] for r in rows]),
                "satellite": sat}

    @property
    def watch(self) -> np.ndarray:
        tr, c = self.terrain, self.ctx.cfg
        return (tr["c_elev"] >= c.watch_min_elevation_m) & (tr["c_slope"] >= c.watch_min_slope_deg)

    def _reference_window(self, track: list[Acquisition], pol: str, folder: Path, since: datetime,
                          say: Callable[[str], None]) -> int:
        """Make curves for a track; if the archive changed inside the reference year, keep one side only."""
        year = int(folder.parent.name.removeprefix("ref"))
        whole = (datetime(year, 1, 1, tzinfo=UTC), datetime(year + 1, 1, 1, tzinfo=UTC))
        note = folder / "reference.json"
        if note.exists():
            w = json.loads(note.read_text())
            return self._add_track(track, pol, folder, (datetime.fromisoformat(w["from"]), datetime.fromisoformat(w["to"])), since, say)
        added, window = self._add_track(track, pol, folder, whole, since, say), whole
        pos = self._positions(folder, whole[1])
        if pos is None:
            return added
        *_, breaks = T.join_versions(pos["y"], pos["match"], pos["satellite"])
        cuts = [datetime.fromtimestamp(pos["day"][i] * 86400 - 3600, UTC) for i in breaks]
        cuts = [c for c in cuts if whole[0] < c < whole[1]]
        if cuts:
            edges = [whole[0], *cuts, whole[1]]
            count = [sum(a <= q.datetime < b for q in track) for a, b in zip(edges, edges[1:], strict=False)]
            k = len(count) - 1 - int(np.argmax(count[::-1]))  # the later side wins a tie
            if count[k] >= self.cfg.min_reference_images:
                window = (edges[k], edges[k + 1])
                say(f"slopes {self.ctx.cfg.id}: archive change in {year}; reference limited to {window[0]:%d %b} - {window[1]:%d %b}")
                for p in folder.glob("*.npz"):
                    p.unlink()
                added = self._add_track(track, pol, folder, window, since, say)
        note.write_text(json.dumps({"from": window[0].isoformat(), "to": window[1].isoformat()}))
        return added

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
                res_added += self._reference_window(track, pol, self._folder(orbit, pol, year), since, say)
        res = self.evaluate(end)
        res.images_added = res_added
        return res

    def series(self, end: datetime, measure: str = "y") -> dict | None:
        """Standardised score of every slope unit for every pass up to ``end``: slip (``y``) or ``loss`` of match."""
        per: dict[str, list] = defaultdict(list)
        changes: dict[str, list[str]] = {}
        for folder in sorted((self.root / CURVES / f"ref{end.year - 1}").glob("R*")):
            pos = self._positions(folder, end)
            if pos is None:
                continue
            y, spent, widen, breaks = T.join_versions(pos[measure], pos["match"], pos["satellite"])
            days, name = pos["day"], folder.name.split("_")[0]
            if breaks:
                changes[folder.name] = [f"{datetime.fromtimestamp(days[i] * 86400, UTC):%Y-%m-%d}" for i in breaks]
            res, sd = T.shared_mode_scores(y, days, modes=self.cfg.shared_patterns, window=self.cfg.history_days,
                                           min_n=self.cfg.min_images)
            res[spent] = np.nan
            per[name].append((days, res, sd * widen[:, None, None]))
        return {**T.merge_looks(per), "changes": changes} if per else None

    def _scored(self, lk: dict, end: datetime) -> dict | None:
        """Scores, network thresholds and alarms of the last 30 days for one measure."""
        days, now = lk["day"], _days(end)
        year, recent = days > now - 365.25, days > now - 30
        n = np.isfinite(lk["z"][year]).sum(axis=0)
        units = n >= 10
        if not units.any():
            return None
        score = slope_scores(np.where(units, lk["z"], np.nan).reshape(len(days), -1), self.cfg.passes)
        thr = network_thresholds(score, float(year.sum()), self.cfg.false_alarms_per_year)
        passes = []
        for t in np.flatnonzero(year):
            hit = np.flatnonzero(score[t] > thr[t])
            passes.append({"pass": datetime.fromtimestamp(days[t] * 86400, UTC).isoformat(timespec="seconds"),
                           "track": str(lk["track"][t]), "units_scored": int(np.isfinite(score[t]).sum()),
                           "threshold": round(float(thr[t]), 2) if np.isfinite(thr[t]) else None,
                           "alarms": [(*(int(v) for v in divmod(int(h), units.shape[1])), round(float(score[t][h]), 2)) for h in hit]})
        return {"n": n, "units": units, "recent": recent, "threshold": float(thr[-1]), "passes": passes,
                "alarm": (score[recent] > thr[recent, None]).any(axis=0).reshape(units.shape),
                "top": np.maximum(score[recent].max(axis=0, initial=0.0), 0.0).reshape(units.shape)}

    def evaluate(self, end: datetime) -> SlopeResult:
        lk = self.series(end)
        if lk is None:
            return SlopeResult()
        q = self._scored(lk, end)
        if q is None:
            return SlopeResult(version_changes=lk["changes"])
        lost = self.series(end, "loss")
        e = self._scored(lost, end) if lost else None
        days, n, units, recent, alarm, top = lk["day"], q["n"], q["units"], q["recent"], q["alarm"], q["top"]
        b, be = q["threshold"], e["threshold"] if e else float("inf")
        with np.errstate(invalid="ignore", divide="ignore"):
            w = np.nan_to_num(1.0 / lk["sd"][recent]**2)
            den = w.sum(axis=0)
            slip = np.where(den > 0, (w * np.nan_to_num(lk["slip"][recent])).sum(axis=0) / den, np.nan)
            se = np.where(den > 0, den**-0.5, np.nan)
        tr, out = self.terrain, []
        for r, c in zip(*np.nonzero(units), strict=True):
            x, y = self.grid.xy((r + 0.5) * CELL_PX - 0.5, (c + 0.5) * CELL_PX - 0.5)
            lon, lat = to_lonlat(float(x), float(y), self.grid.epsg)
            last = days[np.flatnonzero(np.isfinite(lk["z"][:, r, c]))[-1]]
            out.append(SlopeUnit(int(r), int(c), float(lon), float(lat), float(tr["c_elev"][r, c]),
                                 float(tr["c_slope"][r, c]), float(top[r, c]), b, float(slip[r, c]), float(se[r, c]),
                                 datetime.fromtimestamp(last * 86400, UTC), float(n[r, c]), bool(alarm[r, c]),
                                 *((float(e["top"][r, c]), be, bool(e["alarm"][r, c])) if e else ())))
        passes = [{"measure": m, **p} for m, s in (("motion", q), ("change", e)) if s for p in s["passes"]]
        return SlopeResult(out, b, be, version_changes=lk["changes"], passes=passes)

    # -- output ----------------------------------------------------------------------------
    def geojson(self, res: SlopeResult) -> dict:
        """Slope units with their scores, for the map."""
        size, feats = CELL_PX * self.grid.res, []  # units overlap: draw only the central cell of each
        for u in res.units:
            x, y = self.grid.xy((u.row + 0.5) * CELL_PX - 0.5, (u.col + 0.5) * CELL_PX - 0.5)
            h = size / 2
            xs, ys = np.array([-h, h, h, -h, -h]) + float(x), np.array([-h, -h, h, h, -h]) + float(y)
            lon, lat = to_lonlat(xs, ys, self.grid.epsg)
            num = lambda v, k=3: round(v, k) if np.isfinite(v) else None  # noqa: E731
            feats.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [
                [[round(float(a), 5), round(float(b), 5)] for a, b in zip(lon, lat, strict=True)]]},
                "properties": {"level": num(u.level), "alarm": u.alarm or u.change_alarm, "score": num(u.score, 2),
                               "slip_alarm": u.alarm, "change_alarm": u.change_alarm, "change_score": num(u.change_score, 2),
                               "slip_m": num(u.slip_m), "slip_se_m": num(u.slip_se_m), "elevation_m": round(u.elevation_m),
                               "slope_deg": round(u.slope_deg), "last_look": u.last_look.isoformat(),
                               "looks_per_year": round(u.looks_per_year)}})
        return {"type": "FeatureCollection", "features": feats,
                "properties": {"aoi": self.ctx.cfg.id, "threshold": round(res.threshold, 2) if np.isfinite(res.threshold) else None,
                               "change_threshold": round(res.change_threshold, 2) if np.isfinite(res.change_threshold) else None,
                               "units": len(res.units), "archive_changes": res.version_changes,
                               "false_alarms_per_year": self.cfg.false_alarms_per_year}}

    def _log_passes(self, res: SlopeResult, now: datetime | None = None) -> None:
        """Append every pass that came after the log was started, with or without an alarm, once and for each measure.

        The budget counts alarm passes among scored passes, so quiet passes and passes without a score have to be on
        record too. Lines are never changed afterwards: what is written is what was known at that time
        (research/PROTOCOL.md, prospective test).
        """
        path, now = self.root / "passes.jsonl", now or datetime.now(UTC)
        if not path.exists():
            path.write_text(json.dumps({"log_started": now.isoformat(timespec="seconds"),
                                        "allowed_per_year": self.cfg.false_alarms_per_year}) + "\n", encoding="utf-8", newline="\n")
        lines = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
        started, known = datetime.fromisoformat(lines[0]["log_started"]), {(a["measure"], a["pass"]) for a in lines[1:]}
        new = []
        for p in res.passes:
            if datetime.fromisoformat(p["pass"]) <= started or (p["measure"], p["pass"]) in known:
                continue
            alarms = []
            for r, c, score in p["alarms"]:
                x, y = self.grid.xy((r + 0.5) * CELL_PX - 0.5, (c + 0.5) * CELL_PX - 0.5)
                lon, lat = to_lonlat(float(x), float(y), self.grid.epsg)
                alarms.append({"row": r, "col": c, "lon": round(float(lon), 5), "lat": round(float(lat), 5), "score": score})
            new.append({"logged": now.isoformat(timespec="seconds"), **p, "alarms": alarms})
        if new:
            with path.open("a", encoding="utf-8", newline="\n") as f:
                f.writelines(json.dumps(a) + "\n" for a in new)

    def save(self, res: SlopeResult) -> Path:
        path = self.root / "latest.geojson"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.geojson(res)), encoding="utf-8")
        tmp.replace(path)
        self._log_passes(res)
        return path

"""How far the open archive misplaces a Sentinel-1 image, from ESA's own annotation.

A GRD product stores, about once a second, a polynomial that turns slant range into ground range. ESA prescribes linear interpolation
between neighbouring polynomials. They can jump, because each uses a terrain height averaged from a coarse model. The terrain-corrected
images in the Planetary Computer behave as if one cubic in time replaced all polynomials of a slice (proposed by users of the archive,
github.com/microsoft/PlanetaryComputer issue 519). Then such a jump is not undone, and the whole neighbourhood of the slice is drawn a few
metres away from its place in range:

    error = ground range(tables, linear in time) - ground range(cubic through all tables)

The error of one image does not matter for speeds; its *change* between two images does, because it looks like motion. It comes from
published numbers only and never looks at the images, so it cannot be tuned to a wanted result.
"""

from __future__ import annotations

import json
import logging
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.polynomial import polynomial
from scipy.interpolate import CubicHermiteSpline

log = logging.getLogger(__name__)
WGS84_A, WGS84_E2 = 6378137.0, 6.69437999014e-3
MAX_CHANGE_M = 1.0  # images whose errors differ by more than this over the area are not compared for speed
HEIGHTS_M = (1500.0, 4500.0, 7000.0)


def _ecef(lon: np.ndarray, lat: np.ndarray, h: np.ndarray | float) -> np.ndarray:
    lo, la = np.radians(lon), np.radians(lat)
    n = WGS84_A / np.sqrt(1 - WGS84_E2 * np.sin(la)**2)
    return np.stack([(n + h) * np.cos(la) * np.cos(lo), (n + h) * np.cos(la) * np.sin(lo), (n * (1 - WGS84_E2) + h) * np.sin(la)], -1)


@dataclass
class SliceGeometry:
    """Orbit and ground-range polynomials of one GRD slice. Times are seconds after its first line."""

    duration: float
    orbit_t: np.ndarray
    orbit_x: np.ndarray
    orbit_v: np.ndarray
    table_t: np.ndarray
    table_r0: np.ndarray
    table_c: np.ndarray  # slant range → ground range, one row per table

    @classmethod
    def from_annotation(cls, xml: bytes | str) -> SliceGeometry:
        root = ET.fromstring(xml)
        info = "imageAnnotation/imageInformation/"
        t0 = np.datetime64(root.findtext(info + "productFirstLineUtcTime"))

        def sec(text: str | None) -> float:
            return float((np.datetime64(text) - t0) / np.timedelta64(1, "ns")) * 1e-9

        orbit = root.findall("generalAnnotation/orbitList/orbit")
        tables = root.findall("coordinateConversion/coordinateConversionList/coordinateConversion")
        coef = [[float(v) for v in c.findtext("srgrCoefficients").split()] for c in tables]
        width = max(map(len, coef))
        return cls(sec(root.findtext(info + "productLastLineUtcTime")), np.array([sec(o.findtext("time")) for o in orbit]),
                   *(np.array([[float(o.findtext(f"{what}/{k}")) for k in "xyz"] for o in orbit]) for what in ("position", "velocity")),
                   np.array([sec(c.findtext("azimuthTime")) for c in tables]), np.array([float(c.findtext("sr0")) for c in tables]),
                   np.array([c + [0.0] * (width - len(c)) for c in coef]))

    def to_json(self) -> str:
        return json.dumps({k: v.tolist() if isinstance(v, np.ndarray) else v for k, v in self.__dict__.items()})

    @classmethod
    def from_json(cls, text: str) -> SliceGeometry:
        return cls(**{k: np.array(v) if isinstance(v, list) else v for k, v in json.loads(text).items()})

    def _seen(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Time and slant range at which the satellite passes points ``x`` (zero Doppler)."""
        pos = CubicHermiteSpline(self.orbit_t, self.orbit_x, self.orbit_v)
        vel, acc = pos.derivative(), pos.derivative(2)
        t = np.full(x.shape[:-1], self.duration / 2)
        for _ in range(12):
            d, v = x - pos(t), vel(t)
            step = (d * v).sum(-1) / ((d * acc(t)).sum(-1) - (v**2).sum(-1))
            t = t - step
            if np.max(np.abs(step)) < 1e-9:
                break
        return t, np.linalg.norm(x - pos(t), axis=-1)

    def error(self, lon: np.ndarray, lat: np.ndarray, height: np.ndarray | float) -> np.ndarray:
        """Displacement (m, away from the radar) of the archive's image at these points; NaN outside the slice."""
        lon, lat = np.broadcast_arrays(np.asarray(lon, float), np.asarray(lat, float))
        t, r = self._seen(_ecef(lon, lat, height))
        ground = np.stack([polynomial.polyval(r - r0, c) for r0, c in zip(self.table_r0, self.table_c, strict=True)])
        i = np.clip(np.searchsorted(self.table_t, t) - 1, 0, len(self.table_t) - 2)
        w = (t - self.table_t[i]) / (self.table_t[i + 1] - self.table_t[i])
        linear = np.take_along_axis(ground, i[None], 0)[0] * (1 - w) + np.take_along_axis(ground, (i + 1)[None], 0)[0] * w
        mid = self.table_t.mean()
        basis = np.vander((self.table_t - mid) / 10, 4)
        coef = np.linalg.lstsq(basis, ground.reshape(len(basis), -1), rcond=None)[0]
        cubic = (np.vander((np.ravel(t) - mid) / 10, 4) * coef.T).sum(1).reshape(t.shape)
        return np.where((t >= 0) & (t <= self.duration), linear - cubic, np.nan)


def annotation(item_id: str, cache: Path) -> SliceGeometry:
    """Geometry of the GRD slice behind an RTC item. A few kB per slice are kept on disk."""
    name = item_id.removesuffix("_rtc")
    path = cache / "annotation" / f"{name}.json"
    if path.exists():
        return SliceGeometry.from_json(path.read_text())
    import planetary_computer

    item = f"https://planetarycomputer.microsoft.com/api/stac/v1/collections/sentinel-1-grd/items/{name}"
    with urllib.request.urlopen(item, timeout=60) as r:
        manifest = json.load(r)["assets"]["safe-manifest"]["href"]
    url = planetary_computer.sign(manifest.rsplit("/", 1)[0] + "/annotation/iw-vv.xml")  # the asset "schema-product-vv" is another file
    with urllib.request.urlopen(url, timeout=120) as r:
        geo = SliceGeometry.from_annotation(r.read())
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_text(geo.to_json())
    tmp.replace(path)
    return geo

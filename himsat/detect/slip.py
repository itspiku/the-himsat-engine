"""Slip tracking: downslope motion of a slope, fitted directly to a radar image time series.

Pairwise offset tracking (:mod:`himsat.detect.velocity`) compares two speckled images chip by chip and
takes the median of the chips. Three things limit it on steep ground, and this module addresses each:

1. **Radar geometry.** RTC images are geocoded with a DEM: an echo is drawn where its range fits the terrain. Ground
   that slides along the slope stays on that terrain, so it is drawn at its true horizontal position, whichever
   way the slope faces. A metre of slip down a slope of angle β moves the image by cos β metres downhill
   (:func:`slip_path`). Slopes in layover or shadow show nothing usable (:func:`radar_visible`). *Until 31 December 2026
   this module used the shift of a point that leaves flat ground, up to twice as large; see docs/RESEARCH_LOG.md, finding 14.*
2. **Reference noise.** Each image is compared with a multi-year, same-season mean of earlier images,
   which has little speckle. Every date gets its own position with its own independent error.
3. **Estimation.** The shifts of interest are far below one pixel, so the image change is linear in
   the slip. With reference ``r``, apparent shift ``p`` per metre and slip ``s``::

       image ≈ a·r + b − s·a·(p·∇r)

   This is a weighted least-squares fit over every pixel of the slope, not a median over chips.

The fit needs only sums over pixels, which add up. :class:`SlipSums` stores them on a fine grid of base
cells, so any larger slope unit is evaluated later without touching the images again.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage

# nominal Sentinel-1 look azimuth (direction the radar looks towards, degrees from north, at ~28°N)
LOOK_AZIMUTH = {"ascending": 79.7, "descending": 280.5}
SUM_NAMES = ("n", "w", "r", "d", "rr", "rd", "dd", "e", "f", "q", "ee", "ff", "ef", "qq", "er", "fr", "qr",
             "ed", "fd", "qd", "qe", "qf")


EARTH_R, ORBIT_H, NEAR_INCIDENCE = 6_371_000.0, 700_000.0, 31.2  # Sentinel-1 IW swath


def incidence_at(footprint_lonlat, lon: float, lat: float, look_azimuth_deg: float) -> float | None:
    """Incidence angle (degrees) at a point, from its ground distance to the near edge of the swath.

    Catalogue items carry the footprint but not the viewing angles. Returns None outside the footprint.
    """
    from shapely.geometry import LineString, Point

    from himsat.geo.grid import from_lonlat, reproject_geom, utm_epsg

    epsg = utm_epsg(lon, lat)
    poly = reproject_geom(footprint_lonlat, 4326, epsg)
    x, y = (float(v) for v in from_lonlat(lon, lat, epsg))
    if not poly.contains(Point(x, y)):
        return None
    lk = np.radians(look_azimuth_deg)
    back = LineString([(x, y), (x - 4e5 * np.sin(lk), y - 4e5 * np.cos(lk))])
    cut = back.intersection(poly)
    near = max((ln.length for ln in getattr(cut, "geoms", [cut]) if ln.distance(Point(x, y)) < 1.0), default=0.0)

    def ground_angle(inc: float) -> float:  # Earth-centre angle between nadir and a point seen at ``inc``
        return inc - np.arcsin(EARTH_R / (EARTH_R + ORBIT_H) * np.sin(inc))

    incs = np.radians(np.linspace(20, 55, 3501))
    target = ground_angle(np.radians(NEAR_INCIDENCE)) + near / EARTH_R
    return float(np.degrees(np.interp(target, ground_angle(incs), incs)))


def slip_path(slope_deg: np.ndarray, aspect_deg: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(East, north) shift in a terrain-corrected image per metre of slip along the line of steepest descent."""
    b, a = np.radians(slope_deg), np.radians(aspect_deg)
    return (np.cos(b) * np.sin(a)).astype("float32"), (np.cos(b) * np.cos(a)).astype("float32")


def radar_visible(slope_deg: np.ndarray, aspect_deg: np.ndarray, incidence_deg: float, look_azimuth_deg: float) -> np.ndarray:
    """False in layover (steeper towards the radar than the line of sight) and in shadow.

    Only the slope itself is considered, not layover or shadow cast by neighbouring terrain.
    """
    towards = np.cos(np.radians(aspect_deg - look_azimuth_deg))  # +1: the slope falls away from the radar
    tilt = np.degrees(np.arctan(np.tan(np.radians(slope_deg)) * towards))
    local = incidence_deg + tilt  # angle between the line of sight and the slope's normal, in the plane of view
    return (local > 0.0) & (local < 90.0)


def condition(db: np.ndarray, low: float = 1.0, high: float = 10.0) -> np.ndarray:
    """Band-pass a dB image (NaN-aware): suppress speckle below ``low`` px and trends above ``high`` px."""
    ok = np.isfinite(db)
    x = np.where(ok, db, 0.0).astype("float32")
    m = ok.astype("float32")

    def blur(sig: float) -> np.ndarray:
        den = ndimage.gaussian_filter(m, sig)
        return ndimage.gaussian_filter(x, sig) / np.maximum(den, 1e-3)

    out = blur(low) - blur(high)
    out[ndimage.gaussian_filter(m, low) < 0.6] = np.nan
    return out


def _derivative(a: np.ndarray, axis: int) -> np.ndarray:
    """Sixth-order central difference (per pixel). The usual two-point difference reads fine radar
    texture as flatter than it is, which overstates slip by about 7 %."""
    k = np.array([-1.0, 9.0, -45.0, 0.0, 45.0, -9.0, 1.0]) / 60.0
    return ndimage.correlate1d(a.astype("float32"), k, axis=axis, mode="nearest").astype("float32")


@dataclass
class Reference:
    """Same-season mean image, its gradients (per metre) and per-pixel inverse-variance weights."""

    mean: np.ndarray
    de: np.ndarray
    dn: np.ndarray
    weight: np.ndarray
    n: int


class ReferenceBuilder:
    """Running mean and variance of conditioned images, so a stack never has to fit in memory."""

    def __init__(self, shape: tuple[int, int]):
        self.n = np.zeros(shape, "float32")
        self.s = np.zeros(shape, "float32")
        self.ss = np.zeros(shape, "float32")
        self.count = 0

    def add(self, img: np.ndarray) -> None:
        ok = np.isfinite(img)
        x = np.where(ok, img, 0.0)
        self.n += ok
        self.s += x
        self.ss += x * x
        self.count += 1

    def without(self, img: np.ndarray) -> ReferenceBuilder:
        """The same stack with one of its images left out."""
        ok = np.isfinite(img)
        x = np.where(ok, img, 0.0)
        out = ReferenceBuilder(img.shape)
        out.n, out.s, out.ss, out.count = self.n - ok, self.s - x, self.ss - x * x, self.count - 1
        return out

    def build(self, res: float, min_fraction: float = 0.7) -> Reference:
        n = np.maximum(self.n, 1)
        mean = self.s / n
        var = np.maximum(self.ss / n - mean**2, 0) * n / np.maximum(n - 1, 1)
        good = self.n >= max(3, min_fraction * self.count)
        typical = float(np.median(var[good])) if good.any() else 1.0
        # shrink towards the typical variance: a handful of images cannot fix a pixel's own variance
        w = np.where(good, 1.0 / (0.5 * var + 0.5 * typical + 1e-6), 0.0)
        w[~ndimage.binary_erosion(good, iterations=3)] = 0.0  # the derivative reaches 3 px
        return Reference(mean, _derivative(mean, 1) / res, -_derivative(mean, 0) / res, w.astype("float32"), self.count)


@dataclass
class SlipSums:
    """Weighted cross-products per base cell. Axis 0 follows ``SUM_NAMES``; the rest is the cell grid."""

    data: np.ndarray

    def __getitem__(self, k: str) -> np.ndarray:
        return self.data[SUM_NAMES.index(k)]


def accumulate(img: np.ndarray, ref: Reference, pe: np.ndarray, pn: np.ndarray, use: np.ndarray,
               labels: np.ndarray, shape: tuple[int, int], clip: float = 4.0) -> SlipSums:
    """Sum the cross-products of one conditioned image with the reference over base cells."""
    m = use & np.isfinite(img) & (ref.weight > 0)
    lab = labels[m]
    d, r, w, e, f = (a[m].astype("float64") for a in (img, ref.mean, ref.weight, ref.de, ref.dn))
    q = pe[m] * e + pn[m] * f
    resid = d - r
    sd = 1.4826 * np.median(np.abs(resid - np.median(resid))) if resid.size else 1.0
    w = w * (np.abs(resid) < clip * max(sd, 1e-6))  # fresh avalanche debris, wet-snow edges
    cols = {"n": (w > 0).astype(float), "w": w, "r": w * r, "d": w * d, "rr": w * r * r, "rd": w * r * d,
            "dd": w * d * d, "e": w * e, "f": w * f, "q": w * q, "ee": w * e * e, "ff": w * f * f,
            "ef": w * e * f, "qq": w * q * q, "er": w * e * r, "fr": w * f * r, "qr": w * q * r,
            "ed": w * e * d, "fd": w * f * d, "qd": w * q * d, "qe": w * q * e, "qf": w * q * f}
    size = shape[0] * shape[1]
    data = np.stack([np.bincount(lab, cols[k], size).reshape(shape) for k in SUM_NAMES])
    return SlipSums(data.astype("float64"))


def base_labels(shape: tuple[int, int], cell_px: int) -> tuple[np.ndarray, tuple[int, int]]:
    rows, cols = np.arange(shape[0]) // cell_px, np.arange(shape[1]) // cell_px
    n = (int(rows[-1]) + 1, int(cols[-1]) + 1)
    return rows[:, None] * n[1] + cols[None, :], n


def solve_shift(s: SlipSums, where: np.ndarray | None = None) -> tuple[float, float, float]:
    """Whole-image (east, north) shift in metres and gain, e.g. over stable ground (co-registration)."""
    def t(k: str) -> float:
        return float(s[k][where].sum() if where is not None else s[k].sum())

    a = np.array([[t("rr"), t("r"), t("er"), t("fr")], [t("r"), t("w"), t("e"), t("f")],
                  [t("er"), t("e"), t("ee"), t("ef")], [t("fr"), t("f"), t("ef"), t("ff")]])
    try:
        c = np.linalg.solve(a, np.array([t("rd"), t("d"), t("ed"), t("fd")]))
    except np.linalg.LinAlgError:
        return 0.0, 0.0, 0.0
    if c[0] <= 0.05:
        return 0.0, 0.0, float(c[0])
    return float(-c[2] / c[0]), float(-c[3] / c[0]), float(c[0])


def pool(s: SlipSums, size: int) -> SlipSums:
    """Sum base cells over a sliding ``size``×``size`` window (same grid, overlapping slope units)."""
    if size <= 1:
        return s
    return SlipSums(np.stack([ndimage.uniform_filter(a, size, mode="constant") * size**2 for a in s.data]))


def solve_slip(s: SlipSums, shift: tuple[float, float] = (0.0, 0.0), min_pixels: int = 150,
               min_gain: float = 0.2) -> dict[str, np.ndarray]:
    """Slip (m, positive downslope), formal standard error, gain and correlation for every cell.

    ``shift`` is the image-wide co-registration error, removed before solving.
    """
    te, tn = shift
    # Two passes: the shift correction scales with the gain, which the first pass provides.
    gain = np.ones_like(s["w"])
    for _ in range(2):
        rd = s["rd"] + gain * (te * s["er"] + tn * s["fr"])
        d0 = s["d"] + gain * (te * s["e"] + tn * s["f"])
        qd = s["qd"] + gain * (te * s["qe"] + tn * s["qf"])
        w = np.maximum(s["w"], 1e-9)
        # eliminate the intercept, then solve the 2x2 system in (gain, −gain·slip)
        rr, qq, rq = s["rr"] - s["r"]**2 / w, s["qq"] - s["q"]**2 / w, s["qr"] - s["r"] * s["q"] / w
        yr, yq = rd - s["r"] * d0 / w, qd - s["q"] * d0 / w
        det = rr * qq - rq**2
        with np.errstate(divide="ignore", invalid="ignore"):
            gain = np.where(det > 0, (qq * yr - rq * yq) / det, np.nan)
            cq = np.where(det > 0, (rr * yq - rq * yr) / det, np.nan)
        gain = np.where(np.isfinite(gain), gain, 0.0)
    yy = np.maximum(s["dd"] - s["d"]**2 / np.maximum(s["w"], 1e-9), 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        rss = np.maximum(yy - gain * yr - cq * yq, 0)
        sigma2 = rss / np.maximum(s["n"] - 3, 1)
        slip = -cq / gain
        se = np.sqrt(sigma2 * rr / det) / np.abs(gain)
        corr = yr / np.sqrt(rr * yy)
    bad = (s["n"] < min_pixels) | (gain < min_gain) | ~np.isfinite(slip)
    out = {"slip": slip, "se": se, "gain": gain, "corr": corr}
    return {k: np.where(bad, np.nan, v) for k, v in out.items()} | {"n": s["n"]}

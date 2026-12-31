"""Slope slip from stacked correlation curves.

Single-chip offset tracking picks the best match of every chip and averages the results. On steep, noisy
slopes many of those picks are wrong. Here every chip instead reports how well *each* amount of downslope
slip fits: its correlation surface is sampled along the path that slip takes in this radar geometry. The
curves of all chips on a slope are added, and the best slip is picked once, from the sum.

The curves are evaluated from the Fourier series of the correlation, not interpolated from its pixel grid:
interpolation pulls peaks towards whole pixels, by up to 0.8 m of slip on synthetic ground.

Images are compared with the mean image of one reference year. See ``docs/RESEARCH_LOG.md`` for the tests
against offset tracking (:mod:`himsat.detect.velocity`) and least squares (:mod:`himsat.detect.slip`).
"""

from __future__ import annotations

import numpy as np
import torch
from scipy import ndimage

from himsat.detect.slip import ReferenceBuilder
from himsat.geo.grid import Grid

CHIP, STEP, HALF, CELL = 48, 16, 8, 30  # pixels: chip, chip spacing, largest shift, slope cell
SLIPS = np.linspace(-12.0, 12.0, 49)  # metres of downslope slip
MIN_CHIPS, MIN_PEAK = 12, 0.05  # per slope unit


def highpass(img: np.ndarray, device: str, chip: int = CHIP) -> torch.Tensor:
    ok = np.isfinite(img)
    a = np.where(ok, img, np.nanmean(img)).astype("float32")
    a -= ndimage.gaussian_filter(a, chip / 6)
    a[~ok] = 0
    return torch.tensor(a, device=device)


class ProfileMatcher:
    """Correlation curves on one track. ``pe``/``pn``: apparent shift per metre of slip (``slip_sensitivity``)."""

    def __init__(self, grid: Grid, use: np.ndarray, stable: np.ndarray, pe: np.ndarray, pn: np.ndarray,
                 device: str | None = None, chip: int = CHIP, step: int = STEP):
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.res, self.chip, h = grid.res, chip, chip // 2
        self.rows, self.cols = np.arange(h, grid.height - h, step), np.arange(h, grid.width - h, step)
        ix = np.ix_(self.rows, self.cols)
        self.use, self.stable, self.pe, self.pn = use[ix], stable[ix], pe[ix], pn[ix]
        self.shape = ((grid.height + CELL - 1) // CELL, (grid.width + CELL - 1) // CELL)
        self.cell = (self.rows // CELL)[:, None] * self.shape[1] + (self.cols // CELL)[None, :]
        w = torch.hann_window(chip, periodic=False, device=self.device)
        self.win = w[:, None] * w[None]
        f = torch.fft.fftfreq(chip, device=self.device) * 2 * np.pi
        self.freq = torch.where(f <= -np.pi + 1e-6, 0.0, f)  # the Nyquist term has no defined sub-pixel phase
        self.keep = (f > -np.pi + 1e-6).float()[:, None] * (f > -np.pi + 1e-6).float()[None]
        self.power = torch.fft.fft2(self.win).abs()**2  # overlap of the two windows at each shift

    def reference(self, stack: ReferenceBuilder) -> tuple[torch.Tensor, np.ndarray]:
        ok = stack.n >= max(3, 0.7 * stack.count)
        return highpass(np.where(ok, stack.s / np.maximum(stack.n, 1), np.nan).astype("float32"), self.device, self.chip), ok

    def _spectra(self, a: torch.Tensor, b: torch.Tensor, i: np.ndarray, j: np.ndarray) -> torch.Tensor:
        """Cross-spectra of the chip pairs centred on nodes (i, j)."""
        h = self.chip // 2
        r, c = torch.tensor(self.rows[i] - h, device=self.device), torch.tensor(self.cols[j] - h, device=self.device)

        def chips(x: torch.Tensor) -> torch.Tensor:
            q = x.unfold(0, self.chip, 1).unfold(1, self.chip, 1)[r, c]
            q = q - q.mean((1, 2), keepdim=True)
            return torch.fft.fft2(q / q.std((1, 2), keepdim=True).clamp_min(1e-6) * self.win)

        return chips(a).conj() * chips(b)

    def _overlap(self) -> torch.Tensor:
        w = torch.fft.fftshift(torch.fft.ifft2(self.power).real)
        h = self.chip // 2
        return w[h - HALF:h + HALF + 1, h - HALF:h + HALF + 1]

    def _surfaces(self, spec: torch.Tensor) -> torch.Tensor:
        h = self.chip // 2
        cc = torch.fft.fftshift(torch.fft.ifft2(spec).real, dim=(1, 2))[:, h - HALF:h + HALF + 1, h - HALF:h + HALF + 1]
        return cc / self._overlap()

    def _along(self, spec: torch.Tensor, y: torch.Tensor, x: torch.Tensor) -> torch.Tensor:
        """Exact correlation of every chip at its own shifts (y, x), each (chip, slip)."""
        ey, ex = torch.exp(1j * y[..., None] * self.freq), torch.exp(1j * x[..., None] * self.freq)
        cc = (torch.bmm(ey, spec * self.keep) * ex).sum(-1).real
        ov = ((ey @ (self.power * self.keep).to(ey.dtype)) * ex).sum(-1).real
        return cc / ov

    def _shift(self, ref: torch.Tensor, img: torch.Tensor, i: np.ndarray, j: np.ndarray) -> tuple[float, float]:
        """Residual co-registration (rows, columns): median single-chip match on gentle ground."""
        off = [np.empty((0, 2))]
        for k in range(0, i.size, 2048):
            s = self._surfaces(self._spectra(ref, img, i[k:k + 2048], j[k:k + 2048]))
            n, w = torch.arange(len(s), device=self.device), 2 * HALF + 1
            m, idx = s.reshape(len(s), -1).max(1)
            r, c = (idx // w).clamp(1, w - 2), (idx % w).clamp(1, w - 2)
            v, up, dn, lf, rt = s[n, r, c], s[n, r - 1, c], s[n, r + 1, c], s[n, r, c - 1], s[n, r, c + 1]
            y = r + 0.5 * (up - dn) / (up - 2 * v + dn) - HALF
            x = c + 0.5 * (lf - rt) / (lf - 2 * v + rt) - HALF
            off.append(torch.stack([y, x], 1)[m > 0.15].cpu().numpy())
        o = np.concatenate(off)
        o = o[np.isfinite(o).all(axis=1)]
        return (0.0, 0.0) if len(o) < 20 else tuple(float(v) for v in np.median(o, axis=0))

    def match(self, ref: torch.Tensor, ok_ref: np.ndarray, db: np.ndarray) -> tuple[np.ndarray, np.ndarray, tuple[float, float]]:
        """Sum of curves and number of chips per cell, and the co-registration shift in pixels."""
        img = highpass(db, self.device, self.chip)
        seen = np.isfinite(db) & ok_ref
        full = ndimage.uniform_filter(seen.astype("float32"), self.chip)[np.ix_(self.rows, self.cols)] > 0.9
        dy, dx = self._shift(ref, img, *np.nonzero(full & self.stable))
        size = self.shape[0] * self.shape[1]
        out, cnt = np.zeros((size, len(SLIPS))), np.zeros(size)
        i, j = np.nonzero(full & self.use)
        t = torch.tensor(SLIPS, device=self.device, dtype=torch.float32)
        for k in range(0, i.size, 2048):
            a, b = i[k:k + 2048], j[k:k + 2048]
            pe, pn = (torch.tensor(p[a, b], device=self.device).float()[:, None] for p in (self.pe, self.pn))
            p = self._along(self._spectra(ref, img, a, b), -pn * t / self.res + dy, pe * t / self.res + dx).cpu().numpy()
            lab = self.cell[a, b]
            np.add.at(out, lab, p)
            np.add.at(cnt, lab, 1)
        return out.reshape(*self.shape, -1).astype("float32"), cnt.reshape(self.shape).astype("float32"), (dy, dx)


def unit_slip(prof: np.ndarray, n: np.ndarray, size: int = 3) -> np.ndarray:
    """Slip (m) of the ``size`` x ``size``-cell unit centred on every cell: one peak per summed curve."""
    k = np.ones(size)
    p = ndimage.convolve1d(ndimage.convolve1d(prof, k, 0, mode="constant"), k, 1, mode="constant")
    c = np.round(ndimage.convolve1d(ndimage.convolve1d(n, k, 0, mode="constant"), k, 1, mode="constant"))
    m = p / np.maximum(c, 1)[..., None]
    i = np.clip(m.argmax(-1), 1, m.shape[-1] - 2)
    lo, top, hi = (np.take_along_axis(m, (i + q)[..., None], -1)[..., 0] for q in (-1, 0, 1))
    with np.errstate(invalid="ignore", divide="ignore"):
        off = 0.5 * (lo - hi) / (lo - 2 * top + hi)
    good = (c >= MIN_CHIPS) & (top > MIN_PEAK) & (np.abs(off) <= 1)
    return np.where(good, SLIPS[i] + off * (SLIPS[1] - SLIPS[0]), np.nan)


MATCH_SCALE = 20.0  # scatter of a unit's match is ~0.02; times 20 it has the size of the slip scatter in metres


def unit_match(prof: np.ndarray, n: np.ndarray, size: int = 3) -> np.ndarray:
    """Height of the best match of every unit: it falls when the surface stops looking like the reference."""
    k = np.ones(size)
    p = ndimage.convolve1d(ndimage.convolve1d(prof, k, 0, mode="constant"), k, 1, mode="constant")
    c = np.round(ndimage.convolve1d(ndimage.convolve1d(n, k, 0, mode="constant"), k, 1, mode="constant"))
    return np.where(c >= MIN_CHIPS, p.max(-1) / np.maximum(c, 1), np.nan)


def match_quality(prof: np.ndarray, n: np.ndarray, where: np.ndarray) -> float:
    """Typical height of the correlation peak over the cells ``where``: a collapse means a different product."""
    k = where & (n > 0)
    return float(np.median(prof[k].max(-1) / n[k])) if k.any() else 0.0


def shift_curves(prof: np.ndarray, slip: float) -> np.ndarray:
    """The curves that the same ground would give after ``slip`` more metres of motion (for injections)."""
    i = np.clip(np.arange(len(SLIPS)) - slip / (SLIPS[1] - SLIPS[0]), 0, len(SLIPS) - 1)
    f = np.floor(i).astype(int)
    w = (i - f).astype("float32")
    return prof[..., f] * (1 - w) + prof[..., np.minimum(f + 1, len(SLIPS) - 1)] * w

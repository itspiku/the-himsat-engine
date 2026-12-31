"""Stacked correlation curves on synthetic ground with a known slip."""

import numpy as np
import pytest
from scipy import ndimage

from himsat.detect.slip import ReferenceBuilder
from himsat.geo.grid import Grid

pytest.importorskip("torch")  # optional: the [slopes] extra
from himsat.detect import profiles as P  # noqa: E402

GRID = Grid(epsg=32645, x0=0.0, y0=3600.0, res=10.0, width=360, height=360)


def _pair(slip, pe=0.9, pn=-0.4, noise=1.0, seed=0):
    rng = np.random.default_rng(seed)
    tex = 3 * ndimage.gaussian_filter(rng.normal(size=GRID.shape), 1.5) / 0.19
    use = np.zeros(GRID.shape, bool)
    use[:, :210] = True
    moved = ndimage.shift(tex, (-pn * slip / 10, pe * slip / 10), order=3, mode="nearest")
    img = np.where(use, moved, tex) + rng.normal(0, noise, GRID.shape)
    img = ndimage.shift(img, (0.3, -0.2), order=3, mode="nearest")  # imperfect co-registration
    b = ReferenceBuilder(GRID.shape)
    for _ in range(8):
        b.add((tex + rng.normal(0, noise, GRID.shape)).astype("float32"))
    stable = np.zeros(GRID.shape, bool)
    stable[:, 260:] = True
    f = np.ones(GRID.shape, "float32")
    m = P.ProfileMatcher(GRID, use, stable, pe * f, pn * f, device="cpu")
    return m, m.match(*m.reference(b), img.astype("float32"))


@pytest.mark.parametrize("slip", [0.0, 1.0, 4.0, -2.0])
def test_known_slip_is_recovered(slip):
    _, (prof, n, shift) = _pair(slip)
    y = P.unit_slip(prof, n)[2:10, 2:5]
    assert np.nanmedian(y) == pytest.approx(slip, abs=0.25)
    assert shift == pytest.approx((0.3, -0.2), abs=0.1)


def test_injected_curves_match_injected_motion():
    _, (prof, n, _) = _pair(0.0)
    y0, y1 = P.unit_slip(prof, n), P.unit_slip(P.shift_curves(prof, 2.0), n)
    assert np.nanmedian((y1 - y0)[2:10, 2:5]) == pytest.approx(2.0, abs=0.1)


def test_cells_without_steep_ground_give_nothing():
    _, (prof, n, _) = _pair(1.0)
    assert np.isnan(P.unit_slip(prof, n)[:, 9:]).all()

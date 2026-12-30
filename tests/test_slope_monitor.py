"""The live slope stage on a synthetic mountain: one slope accelerates, the rest stay put."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pytest
from scipy import ndimage

from himsat.detect import slip as S
from himsat.geo.grid import Grid
from himsat.ingest.stac import Acquisition, SceneItem
from himsat.pipeline import slip as P

GRID = Grid.from_lonlat_bbox((85.50, 28.20, 85.524, 28.2215), 10.0)
END = datetime(2025, 8, 1, tzinfo=UTC)
DAYS = 12


class FakeCatalog:
    """Acquisitions every 12 days on one ascending track."""

    def search_s1(self, bbox, start, end):
        out, t = [], datetime(2020, 1, 3, 12, tzinfo=UTC)
        while t < end:
            if t >= start:
                out.append(SceneItem(id=t.isoformat(), collection="c", sensor="S1", datetime=t, platform="S1A",
                                     assets={"VV": f"mem://{t.isoformat()}"}, relative_orbit=85, orbit_state="ascending"))
            t += timedelta(days=DAYS)
        return out


def _world(monkeypatch, tmp_path, slip_m):
    rng = np.random.default_rng(0)
    h, w = GRID.shape
    texture = 4 * ndimage.gaussian_filter(rng.normal(size=(h, w)), 1.5) / 0.19
    dem = (4500 + 5.5 * (w - np.arange(w)))[None, :].repeat(h, 0).astype("float32")  # 29 degrees, faces east
    slope, aspect = P.slope_aspect(dem, 10.0)
    pe, _ = S.slip_sensitivity(slope, aspect, 39.0, S.LOOK_AZIMUTH["ascending"])
    zone = np.zeros((h, w), bool)
    zone[60:150, 60:150] = True

    def read(href, grid, **kw):
        t = datetime.fromisoformat(href.removeprefix("mem://"))
        left = (END - t).total_seconds() / 86400
        s = slip_m * np.log(60 / np.clip(left, 2, 60)) / np.log(30)
        moved = np.where(zone, ndimage.shift(texture, (0, float(np.median(pe)) * s / 10), order=3, mode="nearest"), texture)
        noise = np.random.default_rng(int(t.timestamp()) % 2**31).normal(0, 1.5, texture.shape)
        return (10 ** ((moved + noise - 10) / 10)).astype("float32")

    monkeypatch.setattr(P, "read_to_grid", read)
    monkeypatch.setattr(P, "load_dem", lambda g, c=None: dem)
    cfg = SimpleNamespace(id="demo", bbox=(85.50, 28.20, 85.524, 28.2215), watch_min_elevation_m=3300, watch_min_slope_deg=20)
    ctx = SimpleNamespace(cfg=cfg, grid=GRID, products=tmp_path, catalog=FakeCatalog(), settings=SimpleNamespace(io_workers=4))
    m = P.SlopeMonitor(ctx, P.SlopeConfig(false_alarms_per_year=2.0))
    flat = np.zeros(GRID.shape, bool)
    flat[:, 180:] = True  # nothing is gentle enough in this toy scene: declare a stable part
    m.terrain["stable"] = flat
    return m


@pytest.fixture(scope="module")
def monkeymodule():
    with pytest.MonkeyPatch.context() as mp:
        yield mp


def test_moving_slope_stands_out_and_update_is_incremental(monkeymodule, tmp_path_factory):
    m = _world(monkeymodule, tmp_path_factory.mktemp("slopes"), slip_m=6.0)
    res = m.update(end=END, since_days=800)
    assert res.images_added > 50 and res.units
    lv = {(u.row, u.col): u.level for u in res.units}
    inside, outside = lv[(3, 3)], [v for (r, c), v in lv.items() if r >= 6 or c >= 6]
    assert inside > max(outside)
    assert inside > 0.6
    unit = next(u for u in res.units if (u.row, u.col) == (3, 3))
    assert unit.slip_m > 1.0
    assert m.update(end=END, since_days=800).images_added == 0  # nothing new: nothing recomputed
    gj = m.geojson(res)
    assert gj["properties"]["units"] == len(gj["features"])
    assert m.save(res).exists()


def test_reference_year_is_complete_and_leaves_the_image_itself_out(monkeymodule, tmp_path_factory):
    m = _world(monkeymodule, tmp_path_factory.mktemp("ref"), slip_m=0.0)
    scenes = FakeCatalog().search_s1(None, datetime(2020, 1, 1, tzinfo=UTC), END)
    acqs = [Acquisition("S1", i.id.replace(":", ""), i.datetime, "S1A", 85, "ascending", [i]) for i in scenes]
    b, used = m.reference(acqs, 85, "VV", 2024)
    assert used == {a.key for a in acqs if a.datetime.year == 2024}
    img = m._image(next(a for a in acqs if a.key in used), "VV")
    left = b.without(img)
    assert left.count == b.count - 1
    np.testing.assert_allclose(left.s + np.nan_to_num(img), b.s, atol=1e-3)
    assert m.reference(acqs, 85, "VV", 2019) is None

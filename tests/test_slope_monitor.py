"""The live slope stage on a synthetic mountain: one slope accelerates, the rest stay put."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pytest
from scipy import ndimage

from himsat.detect import slip as S
from himsat.geo.grid import Grid
from himsat.ingest.stac import Acquisition, SceneItem

pytest.importorskip("torch")  # optional: the [slopes] extra
from himsat.pipeline import slip as P  # noqa: E402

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


def _world(monkeypatch, tmp_path, slip_m, jump_at=None, buried_from=None):
    rng = np.random.default_rng(0)
    h, w = GRID.shape
    texture = 4 * ndimage.gaussian_filter(rng.normal(size=(h, w)), 1.5) / 0.19
    dem = (4500 + 5.5 * (w - np.arange(w)))[None, :].repeat(h, 0).astype("float32")  # 29 degrees, faces east
    slope, aspect = P.slope_aspect(dem, 10.0)
    pe, _ = S.slip_path(slope, aspect)
    zone = np.zeros((h, w), bool)
    zone[60:150, 60:150] = True

    rr, cc = np.indices((h, w), dtype="float32")
    warp = 3.0 * ndimage.zoom(np.random.default_rng(1).normal(size=(9, 9)), (h / 9, w / 9), order=1)[:h, :w]
    warp[:, 180:] = 0
    jumped = ndimage.map_coordinates(texture, [rr, cc - warp], order=3, mode="nearest")

    def read(href, grid, **kw):
        t = datetime.fromisoformat(href.removeprefix("mem://"))
        left = (END - t).total_seconds() / 86400
        s = slip_m * np.log(60 / np.clip(left, 2, 60)) / np.log(30)
        # a new geocoding moves every place by its own amount
        ground = texture if jump_at is None or t < jump_at else jumped
        moved = np.where(zone, ndimage.shift(ground, (0, float(np.median(pe)) * s / 10), order=3, mode="nearest"), ground)
        if buried_from is not None and t >= buried_from:  # debris covers the slope: nothing moved, all looks new
            moved = np.where(zone, texture[::-1, ::-1], moved)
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
    res = m.update(end=END)
    assert res.images_added > 80 and res.units
    lv = {(u.row, u.col): u.score for u in res.units}
    inside, outside = lv[(3, 3)], [v for (r, c), v in lv.items() if r >= 7 or c >= 7]
    assert not outside or inside > max(outside)
    unit = next(u for u in res.units if (u.row, u.col) == (3, 3))
    assert unit.alarm and unit.level == 1.0
    assert unit.slip_m > 1.0
    assert m.update(end=END).images_added == 0  # nothing new: nothing recomputed
    gj = m.geojson(res)
    assert gj["properties"]["units"] == len(gj["features"])
    assert m.save(res).exists()


def test_a_buried_slope_is_reported_as_change_not_as_motion(monkeymodule, tmp_path_factory):
    m = _world(monkeymodule, tmp_path_factory.mktemp("buried"), slip_m=0.0, buried_from=END - timedelta(days=20))
    res = m.update(end=END)
    unit = next(u for u in res.units if (u.row, u.col) == (3, 3))
    assert unit.change_alarm and unit in res.alarms and unit.level == 1.0
    assert not [u for u in res.alarms if u.row >= 7 or u.col >= 7]
    p = next(f["properties"] for f in m.geojson(res)["features"] if f["properties"]["change_alarm"])
    assert p["alarm"] and p["change_score"] > 0
    # the prospective log: starts now, then holds every later pass once per measure, quiet ones included
    m._log_passes(res, now=END - timedelta(days=60))
    m._log_passes(res, now=END)
    m._log_passes(res, now=END + timedelta(days=1))
    head, *lines = [json.loads(x) for x in (m.root / "passes.jsonl").read_text().splitlines()]
    assert datetime.fromisoformat(head["log_started"]) == END - timedelta(days=60)
    assert len(lines) == len({(a["measure"], a["pass"]) for a in lines})
    assert all(datetime.fromisoformat(a["pass"]) > END - timedelta(days=60) for a in lines)
    change = [a for a in lines if a["measure"] == "change"]
    assert any((x["row"], x["col"]) == (3, 3) for a in change for x in a["alarms"])
    assert any(not a["alarms"] and a["units_scored"] for a in change)


def test_quiet_slopes_do_not_alarm(monkeymodule, tmp_path_factory):
    m = _world(monkeymodule, tmp_path_factory.mktemp("quiet"), slip_m=0.0)
    assert not m.update(end=END).alarms


def test_reference_leaves_the_image_itself_out(monkeymodule, tmp_path_factory):
    m = _world(monkeymodule, tmp_path_factory.mktemp("ref"), slip_m=0.0)
    scenes = FakeCatalog().search_s1(None, datetime(2020, 1, 1, tzinfo=UTC), END)
    acqs = [Acquisition("S1", i.id.replace(":", ""), i.datetime, "S1A", 85, "ascending", [i]) for i in scenes]
    year = lambda y: (datetime(y, 1, 1, tzinfo=UTC), datetime(y + 1, 1, 1, tzinfo=UTC))  # noqa: E731
    b, used = m.reference(acqs, "VV", year(2024))
    assert used == {a.key for a in acqs if a.datetime.year == 2024}
    img = m._image(next(a for a in acqs if a.key in used), "VV")
    left = b.without(img)
    assert left.count == b.count - 1
    np.testing.assert_allclose(left.s + np.nan_to_num(img), b.s, atol=1e-2)
    assert m.reference(acqs, "VV", year(2019)) is None


def test_an_archive_change_inside_the_reference_year_splits_the_reference(monkeymodule, tmp_path_factory, monkeypatch):
    m = _world(monkeymodule, tmp_path_factory.mktemp("jump"), slip_m=0.0, jump_at=datetime(2024, 5, 1, tzinfo=UTC))
    monkeypatch.setattr(P.T, "version_breaks", _breaks_small)
    res = m.update(end=END)
    note = next((m.root / "curves").glob("ref2024/*/reference.json")).read_text()
    assert "2024-05" in note or "2024-04" in note
    assert res.version_changes and not res.alarms


def _breaks_small(y):
    """The real detector wants 50 slopes; the toy scene has fewer, so repeat them."""
    v = y.reshape(len(y), -1)
    return REAL_BREAKS(np.tile(v, (1, 4))[:, :, None])


REAL_BREAKS = P.T.version_breaks

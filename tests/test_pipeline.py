"""End-to-end monitoring cycle on a synthetic AOI (no network).

Catalogue, imagery, DEM and OSM are replaced by synthetic stand-ins; everything else — tiling,
segmentation, lake extraction, site discovery, S1 velocity, exposure routing, risk, alert
composition and policy — is the production code path.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from shapely.geometry import box, mapping
from sqlalchemy import select

from himsat.config import AOIConfig, Settings
from himsat.db.models import Alert, Observation, RiskAssessment, Site, SiteExposure
from himsat.geo.grid import Grid
from himsat.ingest.loader import S1Scene, S2Scene
from himsat.ingest.stac import Acquisition, SceneItem

BBOX = (85.50, 28.30, 85.56, 28.35)
LAKE_CENTRE = (85.53, 28.335)  # lon, lat
VILLAGE = (85.53, 28.305)
T0 = datetime(2026, 6, 1, 5, 0, tzinfo=UTC)


def _dem(grid: Grid) -> np.ndarray:
    """Valley draining south, a flat lake basin at 4500 m, steep glacier slope above it."""
    rows, cols = np.indices(grid.shape)
    x, y = grid.xy(rows, cols)
    from himsat.geo.grid import to_lonlat

    lon, lat = to_lonlat(np.asarray(x), np.asarray(y), grid.epsg)
    dem = 2500 + (lat - 28.30) * 60000 + np.abs(lon - 85.53) * 40000  # ~ +600 m per 1 km north
    basin = np.hypot((lon - LAKE_CENTRE[0]) * 98000, (lat - LAKE_CENTRE[1]) * 111000) < 400
    dem = np.where(basin, 4500.0, dem)
    return dem.astype("float32")


def _lake_mask(grid: Grid, radius_m: float) -> np.ndarray:
    rows, cols = np.indices(grid.shape)
    x, y = grid.xy(rows, cols)
    from himsat.geo.grid import from_lonlat

    cx, cy = from_lonlat(*LAKE_CENTRE, grid.epsg)
    return np.hypot(np.asarray(x) - cx, np.asarray(y) - cy) < radius_m


def _s2(acq: Acquisition, grid: Grid, bands=(), catalog=None, min_valid_fraction=0.0) -> S2Scene:
    days = (acq.datetime - T0).days
    radius = 250 if days < 20 else 300  # area grows ~44 %
    rng = np.random.default_rng(days)
    b = {k: np.full(grid.shape, v, "float32") + rng.normal(0, 0.004, grid.shape).astype("float32")
         for k, v in {"B02": 0.09, "B03": 0.11, "B04": 0.13, "B08": 0.26, "B8A": 0.27, "B11": 0.24,
                      "B12": 0.18}.items()}
    lake = _lake_mask(grid, radius)
    for k, v in {"B02": 0.10, "B03": 0.12, "B04": 0.08, "B08": 0.03, "B8A": 0.03, "B11": 0.02, "B12": 0.01}.items():
        b[k][lake] = v
    scl = np.full(grid.shape, 5, np.uint8)
    return S2Scene(acq.datetime, acq.key, b, scl, 150.0, 70.0)


def _s1(acq: Acquisition, grid: Grid, catalog=None, with_vh=True) -> S1Scene:
    rng = np.random.default_rng(42)
    from scipy import ndimage

    base = ndimage.gaussian_filter(rng.normal(-10, 2, grid.shape), 1.5).astype("float32")
    noise = np.random.default_rng(int(acq.datetime.timestamp())).normal(0, 0.3, grid.shape).astype("float32")
    vv = base + noise
    vv[_lake_mask(grid, 280)] = -23.0
    return S1Scene(acq.datetime, acq.key, acq.relative_orbit, "descending", vv, None)


def _acq(sensor: str, when: datetime, orbit: int) -> Acquisition:
    it = SceneItem(id=f"{sensor}-{when:%Y%m%d}", collection="x", sensor=sensor, datetime=when, platform=f"{sensor}A",
                   assets={}, relative_orbit=orbit, bbox=BBOX, cloud_cover=1.0, sun_azimuth=150.0, sun_elevation=70.0)
    key = f"{sensor}_{sensor}A_{when:%Y%m%dT%H%M}_R{orbit:03d}"
    return Acquisition(sensor, key, when, f"{sensor}A", orbit, "descending", [it])


class FakeCatalog:
    def __init__(self, *_, **__):
        self.s2 = [_acq("S2", T0 + timedelta(days=d), 19) for d in (0, 5, 30, 35)]
        self.s1 = [_acq("S1", T0 + timedelta(days=d, hours=1), 19) for d in (2, 14, 26, 38)]

    def search_s2(self, bbox, start=None, end=None, max_cloud=None):
        return [i for a in self.s2 if start <= a.datetime <= end for i in a.items]

    def search_s1(self, bbox, start=None, end=None):
        return [i for a in self.s1 if start <= a.datetime <= end for i in a.items]

    def sign(self, href):
        return href


@pytest.fixture
def synthetic(monkeypatch, tmp_path):
    import himsat.pipeline.context as ctxmod
    import himsat.pipeline.monitor as mon
    import himsat.pipeline.s1 as s1mod
    import himsat.pipeline.s2 as s2mod
    import himsat.sites.inventory as invmod

    aoi = AOIConfig(id="synthetic", name="Synthetic valley", name_ne="कृत्रिम उपत्यका", bbox=BBOX,
                    exposure_bbox=(85.49, 28.29, 85.57, 28.36), code_prefix="SYN", tile_size_px=1024,
                    min_glacial_lake_elevation_m=3000)
    settings = Settings(data_dir=tmp_path, database_url=f"sqlite:///{(tmp_path / 'db.sqlite').as_posix()}",
                        dispatch_enabled=False, llm_backend="none", cache_enabled=False)
    glacier = box(85.52, 28.340, 85.54, 28.349)
    monkeypatch.setattr(mon, "get_aoi", lambda aoi_id, s=None: aoi)
    monkeypatch.setattr(ctxmod, "Catalog", FakeCatalog)
    monkeypatch.setattr(mon, "AOIContext", lambda cfg, s, products_dir=None: ctxmod.AOIContext(cfg, s, FakeCatalog(), products_dir))
    monkeypatch.setattr(ctxmod, "load_dem", lambda grid, catalog=None: _dem(grid))
    monkeypatch.setattr(ctxmod, "fetch_glaciers", lambda bbox, name, refresh=False: {"features": [
        {"type": "Feature", "geometry": mapping(glacier),
         "properties": {"external_id": "osm:way/1", "name": "Test Glacier", "name_ne": "परीक्षण हिमनदी", "area_km2": 2.0}}]})
    def asset(i, lon, lat, kind, name, name_ne, **kw):
        return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
                "properties": {"external_id": f"osm:node/{i}", "kind": kind, "name": name, "name_ne": name_ne, **kw}}

    monkeypatch.setattr(invmod, "fetch_assets", lambda bbox, name, refresh=False: {"features": [
        asset(7, *VILLAGE, "settlement", "Testgaun", "टेस्टगाउँ"),
        asset(8, 85.53, 28.300, "town", "Testbazar", "टेस्टबजार"),
        asset(9, 85.53, 28.296, "hydropower", "Test Khola Hydropower intake", "टेस्ट खोला जलविद्युत", at_channel=True)]})
    monkeypatch.setattr(s2mod, "load_s2", _s2)
    monkeypatch.setattr(s1mod, "load_s1", _s1)
    return aoi, settings


def test_monitoring_cycle_end_to_end(synthetic):
    from himsat.db.session import session_scope
    from himsat.pipeline.monitor import CycleOptions, run_cycle

    aoi, settings = synthetic
    res = run_cycle(aoi.id, CycleOptions(start=T0 - timedelta(days=1), end=T0 + timedelta(days=40), hindcast=True),
                    db_url=settings.database_url, settings=settings)
    assert res.scenes_failed == 0 and res.scenes_processed == 8
    with session_scope(settings.database_url) as s:
        lakes = s.scalars(select(Site).where(Site.kind == "glacial_lake")).all()
        assert len(lakes) == 1, [x.name for x in lakes]
        lake = lakes[0]
        assert lake.code == "SYN-L0001" and "Test Glacier" in lake.name
        areas = [o.values["area_m2"] for o in s.scalars(select(Observation).where(
            Observation.site_id == lake.id, Observation.kind == "lake_area", Observation.sensor == "S2"))]
        assert len(areas) == 4 and max(areas) / min(areas) > 1.3
        assert s.scalars(select(Observation).where(Observation.site_id == lake.id, Observation.sensor == "S1")).first()
        assert s.scalars(select(Site).where(Site.kind == "glacier")).one().name == "Test Glacier"
        exp = s.scalars(select(SiteExposure).where(SiteExposure.site_id == lake.id)).all()
        assert len(exp) == 3 and min(e.travel_time_min for e in exp) < 15
        last = s.scalars(select(RiskAssessment).where(RiskAssessment.site_id == lake.id)
                         .order_by(RiskAssessment.assessed_at.desc())).first()
        assert "lake_growth_recent_pct" in [r["code"] for r in last.reasons]
        alerts = s.scalars(select(Alert).where(Alert.site_id == lake.id)).all()
        assert alerts and alerts[0].level in ("medium", "high")
        assert "टेस्टगाउँ" in alerts[0].body_ne and "Testgaun" in alerts[0].body_en
        # hindcast: nothing is sent, but an officer is assumed to approve every alert
        assert {(x.status, x.approved_by) for x in alerts} == {("dispatched", "officer (assumed)")}


def test_velocity_never_pairs_two_satellites_or_two_slice_cuts():
    from datetime import UTC, datetime, timedelta

    from himsat.ingest.stac import Acquisition, SceneItem
    from himsat.pipeline.s1 import find_references, same_geometry

    def acq(day, sat, orbit=85):
        t = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=day)
        return Acquisition("S1", f"{sat}_{day}_{orbit}", t, sat, orbit, "ascending", [])

    past = [acq(d, "S1A") for d in (0, 12, 24, 36)] + [acq(d, "S1D") for d in (18, 30, 42)] + [acq(40, "S1A", 19)]
    refs = find_references(acq(48, "S1A"), past, max_days=48)
    assert [r.key for r in refs] == ["S1D_42_85", "S1A_36_85", "S1A_24_85", "S1A_12_85"]
    assert sum(same_geometry(r, acq(48, "S1A")) for r in refs) == 3
    # one satellite only: the same references as ever, none twice
    assert [r.key for r in find_references(acq(48, "S1A"), past[:4], 48)] == ["S1A_36_85", "S1A_24_85", "S1A_12_85"]
    # a new satellite has nothing to measure speed against yet, but change detection still works
    assert [r.key for r in find_references(acq(48, "S1C"), past, 48)] == ["S1D_42_85"]

    def cut(day, lat, sat="S1A", slices=2):
        a = acq(day, sat)
        a.items = [SceneItem(id=f"{day}_{k}", collection="c", sensor="S1", datetime=a.datetime, platform=sat, assets={},
                             properties={"_footprint": {"type": "Polygon", "coordinates": [[
                                 [84, y - .75], [87, y - .75], [87, y + .75], [84, y + .75], [84, y - .75]]]}})
                   for k in range(slices) for y in [lat + 1.5 * k]]
        return a

    assert same_geometry(cut(0, 28.0), cut(12, 28.0009))  # 0.1 km: the same cut
    assert not same_geometry(cut(0, 28.0), cut(12, 28.0225))  # 2.5 km, as on 1 May 2025: metres of false motion
    assert not same_geometry(cut(0, 28.0), cut(12, 28.15))  # 17 km, as at Lhende on 5 May 2026
    assert same_geometry(cut(0, 28.0), cut(12, 29.5, slices=1))  # one of the two slices is missing
    assert not same_geometry(cut(0, 28.0), cut(12, 28.0, "S1D"))


def _live_run(monkeypatch, aoi, settings, now_day, **kw):
    import himsat.alerts.service as svc
    import himsat.pipeline.monitor as mon

    now = T0 + timedelta(days=now_day)
    monkeypatch.setattr(mon, "utcnow", lambda: now)
    monkeypatch.setattr(svc, "utcnow", lambda: now)
    return mon.run_cycle(aoi.id, mon.CycleOptions(**kw), db_url=settings.database_url, settings=settings)


def _statuses(settings):
    from himsat.db.models import Scene
    from himsat.db.session import session_scope

    with session_scope(settings.database_url) as s:
        return {r.key: (r.status, (r.stats or {}).get("failures")) for r in s.scalars(select(Scene))}


def test_live_monitoring_returns_to_failed_and_late_scenes(synthetic, monkeypatch):
    import himsat.pipeline.s2 as s2mod

    aoi, settings = synthetic
    late = _acq("S1", T0 + timedelta(days=26, hours=1), 19).key
    failed = _acq("S2", T0 + timedelta(days=30), 19).key
    monkeypatch.setattr(FakeCatalog, "hidden", {late}, raising=False)
    real = FakeCatalog.search_s1
    monkeypatch.setattr(FakeCatalog, "search_s1", lambda self, *a, **k: [
        i for i in real(self, *a, **k) if f"S1_S1A_{i.datetime:%Y%m%dT%H%M}_R019" not in FakeCatalog.hidden])
    broken = {failed}

    def flaky(acq, *a, **k):
        if acq.key in broken:
            raise OSError("connection reset")
        return _s2(acq, *a, **k)

    monkeypatch.setattr(s2mod, "load_s2", flaky)
    res = _live_run(monkeypatch, aoi, settings, 36, start=T0 - timedelta(days=1))
    assert res.scenes_failed == 1 and _statuses(settings)[failed][0] == "failed"
    assert late not in _statuses(settings)  # not published yet

    _live_run(monkeypatch, aoi, settings, 37)
    assert _statuses(settings)[failed][0] == "failed"  # tried again although newer scenes were processed
    broken.clear()
    FakeCatalog.hidden.clear()
    _live_run(monkeypatch, aoi, settings, 39)
    done = _statuses(settings)
    assert done[failed][0] == "processed" and done[late][0] == "processed"
    assert all(v[0] == "processed" for v in done.values())


def test_a_cycle_in_which_nothing_works_is_recorded_as_failed(synthetic, monkeypatch):
    import himsat.pipeline.monitor as mon
    import himsat.pipeline.s1 as s1mod
    import himsat.pipeline.s2 as s2mod
    from himsat.db.models import PipelineRun
    from himsat.db.session import session_scope

    aoi, settings = synthetic

    def down(*a, **k):
        raise OSError("no network")

    monkeypatch.setattr(s1mod, "load_s1", down)
    monkeypatch.setattr(s2mod, "load_s2", down)
    _live_run(monkeypatch, aoi, settings, 6, start=T0 - timedelta(days=1))
    monkeypatch.setattr(FakeCatalog, "search_s2", down)
    monkeypatch.setattr(mon, "MAX_FAILURES", 5)
    with pytest.raises(OSError):
        _live_run(monkeypatch, aoi, settings, 7)
    with session_scope(settings.database_url) as s:
        runs = s.scalars(select(PipelineRun).order_by(PipelineRun.id)).all()
        assert [r.status for r in runs] == ["failed", "failed"] and "no network" in runs[1].error


def test_a_long_outage_loses_no_scene_and_is_never_called_ok(synthetic, monkeypatch):
    import himsat.pipeline.s1 as s1mod
    import himsat.pipeline.s2 as s2mod
    from himsat.db.models import PipelineRun
    from himsat.db.session import session_scope

    aoi, settings = synthetic
    _live_run(monkeypatch, aoi, settings, 6, start=T0 - timedelta(days=1), dispatch=False)

    def down(*a, **k):
        raise OSError("storage is down")

    good = s1mod.load_s1, s2mod.load_s2
    monkeypatch.setattr(s1mod, "load_s1", down)
    monkeypatch.setattr(s2mod, "load_s2", down)
    for k in range(8):  # the catalogue lists new images, their storage does not answer
        _live_run(monkeypatch, aoi, settings, 36 + k / 8, dispatch=False)
    with session_scope(settings.database_url) as s:
        runs = s.scalars(select(PipelineRun).order_by(PipelineRun.id)).all()
        assert runs[0].status == "ok" and {r.status for r in runs[1:]} == {"failed"}
    monkeypatch.setattr(s1mod, "load_s1", good[0])
    monkeypatch.setattr(s2mod, "load_s2", good[1])
    _live_run(monkeypatch, aoi, settings, 39, dispatch=False)
    assert all(v[0] == "processed" for v in _statuses(settings).values())
    with session_scope(settings.database_url) as s:
        assert s.scalars(select(Alert)).first() is not None  # the lake that grew meanwhile


def test_reading_an_old_scene_again_judges_with_everything_known_today(synthetic, monkeypatch):
    from himsat.db.session import session_scope

    aoi, settings = synthetic
    _live_run(monkeypatch, aoi, settings, 39, start=T0 + timedelta(days=20), dispatch=False)
    with session_scope(settings.database_url) as s:
        newest = s.scalars(select(Site).where(Site.kind == "glacial_lake")).one().latest_assessed_at
    _live_run(monkeypatch, aoi, settings, 39, start=T0 - timedelta(days=1), dispatch=False)  # himsat run --start <old date>
    with session_scope(settings.database_url) as s:
        lake = s.scalars(select(Site).where(Site.kind == "glacial_lake")).one()
        assert lake.latest_assessed_at >= newest
        assert all(a.issued_at >= T0 + timedelta(days=20) for a in s.scalars(select(Alert)))


def test_a_dead_sms_gateway_does_not_lose_the_alert(synthetic, monkeypatch):
    import httpx
    import respx

    from himsat.alerts.service import send_due
    from himsat.db.models import AOI, Delivery, Subscriber
    from himsat.db.session import init_db, session_scope

    aoi, settings = synthetic
    settings = settings.model_copy(update={
        "dispatch_enabled": True, "auto_dispatch_levels": ["high", "medium"], "sms_provider": "sparrow",
        "sparrow_token": "t", "sparrow_from": "f", "sparrow_url": "https://sms.example.org/"})
    init_db(settings.database_url)
    with session_scope(settings.database_url) as s:
        s.add(AOI(id=aoi.id, name="x"))
        s.add_all([Subscriber(name="A", channels=["sms"], phone="1", min_level="medium"),
                   Subscriber(name="B", channels=["webhook"], webhook_url="https://hook.example.org/", min_level="medium")])
    _live_run(monkeypatch, aoi, settings, 6, start=T0 - timedelta(days=1), dispatch=False)
    with respx.mock:
        hook = respx.post("https://hook.example.org/").mock(return_value=httpx.Response(200))
        respx.post("https://sms.example.org/").mock(side_effect=httpx.ConnectError("down"))
        res = _live_run(monkeypatch, aoi, settings, 35.2)
        assert res.scenes_failed == 0 and res.alerts
    sent = hook.call_count
    assert sent >= 1
    with session_scope(settings.database_url) as s:
        assert {d.channel: d.status for d in s.scalars(select(Delivery))} == {"sms": "failed", "webhook": "sent"}
        assert s.scalars(select(Alert).where(Alert.status == "dispatched")).first() is not None
    with respx.mock:
        sms = respx.post("https://sms.example.org/").mock(return_value=httpx.Response(200))
        send_due(settings.database_url, settings, now=T0 + timedelta(days=35.5))  # the gateway is back
        assert sms.call_count >= 1  # and nobody gets the webhook twice (respx would fail on it)
    with session_scope(settings.database_url) as s:
        assert {d.status for d in s.scalars(select(Delivery))} == {"sent"}


def test_exposure_is_computed_once_the_places_are_known(synthetic, monkeypatch):
    import himsat.sites.inventory as invmod
    from himsat.db.session import session_scope

    aoi, settings = synthetic
    known = invmod.fetch_assets

    def offline(*a, **k):
        raise OSError("OpenStreetMap is down")

    monkeypatch.setattr(invmod, "fetch_assets", offline)
    _live_run(monkeypatch, aoi, settings, 6, start=T0 - timedelta(days=1), dispatch=False)
    with session_scope(settings.database_url) as s:
        assert s.scalars(select(SiteExposure)).first() is None
    monkeypatch.setattr(invmod, "fetch_assets", known)
    _live_run(monkeypatch, aoi, settings, 36, dispatch=False)
    with session_scope(settings.database_url) as s:
        lake = s.scalars(select(Site).where(Site.kind == "glacial_lake")).one()
        assert len(s.scalars(select(SiteExposure).where(SiteExposure.site_id == lake.id)).all()) == 3


def test_a_pond_beside_a_lake_does_not_replace_it(session):
    from types import SimpleNamespace

    from shapely.geometry import Point

    from himsat.db.models import AOI
    from himsat.detect.lakes import LakeDetection
    from himsat.pipeline.s2 import _one_per_site
    from himsat.sites.inventory import create_site

    aoi = AOIConfig(id="a", name="A", bbox=BBOX, code_prefix="A")
    session.add(AOI(id="a", name="A"))
    lake = Point(85.53, 28.33).buffer(0.004)
    site = create_site(session, aoi, kind="glacial_lake", geom_lonlat=lake, source="t", attrs={}, elevation_m=4500)

    def det(geom, area):
        return LakeDetection(geom, geom, area, geom.centroid.x, geom.centroid.y, 4500, 1.0, 0.9, 1.0, 100.0, 30.0)

    ctx = SimpleNamespace(cfg=aoi)
    pond = det(Point(85.5345, 28.33).buffer(0.0003), 6_000)
    west, east = det(lake.intersection(box(85.5, 28.3, 85.5299, 28.4)), 300_000), det(
        lake.intersection(box(85.5301, 28.3, 85.56, 28.4)), 290_000)
    out = [x for x, _ in _one_per_site(session, ctx, [west, east, pond])]
    assert sorted(x.area_m2 for x in out) == [6_000, 590_000]  # ice had cut the lake in two
    assert next(x for x in out if x.area_m2 == 6_000).attrs["not_site"] == site.id

    # the lake has quadrupled, and a separate piece lies inside the old outline: both belong to it
    grown = det(Point(85.53, 28.33).buffer(0.008).difference(Point(85.53, 28.33).buffer(0.001)), 2_300_000)
    piece = det(Point(85.53, 28.33).buffer(0.0008), 20_000)
    out = _one_per_site(session, ctx, [grown, piece], {id(grown): ("a", True), id(piece): ("b", True)})
    assert [(x.area_m2, known) for x, known in out] == [(2_320_000, ("a", True))]


def test_a_dammed_river_is_found_when_radar_confirms_the_slide_later(session):
    from types import SimpleNamespace

    from shapely.geometry import Point

    from himsat.db.models import AOI, ChangeEvent
    from himsat.detect.lakes import LakeDetection
    from himsat.pipeline.s2 import _record_lake, barrier_lakes_behind

    aoi = AOIConfig(id="a", name="A", bbox=BBOX, code_prefix="A")
    session.add(AOI(id="a", name="A"))
    geom = Point(85.53, 28.31).buffer(0.002)
    lk = LakeDetection(geom, geom, 90_000, 85.53, 28.31, 1800, 1.0, 0.9, 1.0, 9000.0, 30.0, attrs={"was_dry_land": True})
    ctx = SimpleNamespace(cfg=aoi)
    assert _record_lake(session, ctx, lk, _acq("S2", T0, 19), "t", False, []) is None  # no landslide known yet
    slide = ChangeEvent(aoi_id="a", kind="mass_movement", sensor="S1", detected_at=T0 + timedelta(days=3), lon=85.535,
                        lat=28.312, area_m2=4e5, confidence=0.9, attrs={})
    session.add(slide)
    session.flush()
    touched = set()
    assert barrier_lakes_behind(session, ctx, slide, slide.detected_at, [], touched) == 1
    site = session.scalars(select(Site).where(Site.kind == "barrier_lake")).one()
    assert touched == {site.id} and site.attrs["barrier"] and site.first_seen == T0
    assert barrier_lakes_behind(session, ctx, slide, slide.detected_at, [], touched) == 0  # once only


def test_a_radar_image_processed_late_still_confirms_a_slide(session):
    from types import SimpleNamespace

    from shapely.geometry import Point

    from himsat.db.models import AOI, ChangeEvent
    from himsat.geo.geometry import set_geom
    from himsat.pipeline.s1 import _confirming_event

    session.add(AOI(id="a", name="A"))
    ev = [ChangeEvent(aoi_id="a", kind="mass_movement", sensor="S1", detected_at=T0 + timedelta(days=d), lon=85.53, lat=28.31,
                      area_m2=4e5, confidence=0.9, attrs={"orbit": orbit}) for d, orbit in ((8, 19), (5, 85))]
    for e in ev:
        set_geom(e, Point(85.53, 28.31).buffer(0.003))
        session.add(e)
    session.flush()
    late = _acq("S1", T0 + timedelta(days=5), 85)  # the image of day 5 arrives after that of day 8
    assert _confirming_event(session, SimpleNamespace(cfg=SimpleNamespace(id="a")), ev[1], late) is ev[0]


def test_composites_are_kept_only_for_scenes_that_succeed(tmp_path):
    from himsat.pipeline.context import AOIContext

    ctx = AOIContext(AOIConfig(id="a", name="A", bbox=BBOX, tile_size_px=1024), Settings(data_dir=tmp_path), object())
    tile = ctx.tiles[0]
    ctx.save_composite(tile, {"day": np.zeros(tile.grid.shape, "int32")})
    assert ctx.load_composite(tile) is None  # the scene is not in the database yet
    ctx.discard_composites()
    assert not list(tmp_path.rglob("*.npz"))
    ctx.save_composite(tile, {"day": np.ones(tile.grid.shape, "int32")})
    ctx.commit_composites()
    assert ctx.load_composite(tile)["day"].max() == 1


def test_results_do_not_depend_on_the_number_of_workers(synthetic, tmp_path):
    """Tiles are prepared in parallel. The database must come out the same, in the same order."""
    from sqlalchemy import inspect

    from himsat.db.models import Base
    from himsat.db.session import get_engine, session_scope
    from himsat.pipeline.monitor import CycleOptions, run_cycle

    aoi, settings = synthetic
    aoi.tile_size_px, aoi.tile_overlap_px = 320, 64
    content = []
    for n in (1, 4):
        url = f"sqlite:///{(tmp_path / f'w{n}.sqlite').as_posix()}"
        s_ = settings.model_copy(update={"compute_workers": n, "database_url": url})
        opts = CycleOptions(start=T0 - timedelta(days=1), end=T0 + timedelta(days=40), hindcast=True, products_dir=tmp_path / f"p{n}")
        res = run_cycle(aoi.id, opts, db_url=url, settings=s_)
        assert res.scenes_failed == 0
        rows = {}
        with session_scope(url) as s:
            for m in (x.class_ for x in Base.registry.mappers):
                skip = {"created_at", "updated_at", "processed_at", "started_at", "finished_at", "uid"}
                keys = [c.key for c in inspect(m).column_attrs if c.key not in skip]
                rows[m.__tablename__] = [tuple(repr(getattr(r, k)) for k in keys) for r in s.scalars(select(m))]
        get_engine(url).dispose()
        content.append(rows)
    assert len(content[0]["observations"]) > 8 and content[0]["change_events"] is not None
    for table in content[0]:
        assert content[0][table] == content[1][table], table

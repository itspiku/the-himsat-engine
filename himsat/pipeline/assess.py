"""Risk assessment of sites as of a point in time (+ alert generation)."""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from himsat.alerts.llm import LLMClient
from himsat.alerts.service import RANK, process_assessment
from himsat.config import Settings
from himsat.db.models import Alert, Observation, RiskAssessment, Site, SiteExposure
from himsat.pipeline.context import AOIContext
from himsat.risk.exposure import ExposedAsset, exposure_score
from himsat.risk.features import Obs, site_features
from himsat.risk.model import RiskModel
from himsat.sites import inventory as inv

log = logging.getLogger(__name__)
KEEP_LEVEL = timedelta(days=45)


class Assessor:
    def __init__(self, ctx: AOIContext, settings: Settings, llm: LLMClient | None, dispatch: bool = True,
                 simulate: bool = False):
        self.ctx = ctx
        self.settings = settings
        self.llm = llm
        self.dispatch = dispatch
        self.simulate = simulate  # hindcasts: treat alerts that would go out by themselves as sent
        self.model = RiskModel()
        self._assets: list[dict] | None = None
        self._assets_key = ""

    def assets(self, session: Session) -> list[dict]:
        if self._assets is None:
            self._assets = inv.assets_in_box(session, self.ctx.cfg.routing_bbox)
            what = sorted((a["id"], a["kind"], round(a["lon"], 5), round(a["lat"], 5), a["at_channel"])
                          for a in self._assets)
            self._assets_key = hashlib.sha1(repr(what).encode()).hexdigest()[:16]
        return self._assets

    def ensure_exposure(self, session: Session, site: Site) -> None:
        """Who lives downstream. Computed again when the places change, e.g. after a first run without map data."""
        assets = self.assets(session)
        if (site.attrs or {}).get("exposure_assets") == self._assets_key:
            return
        n = inv.compute_site_exposure(session, site, self.ctx.routing_dem, self.ctx.routing_grid, assets)
        attrs = dict(site.attrs or {})
        attrs["exposure_assets"] = self._assets_key
        attrs["exposed_assets"] = n
        site.attrs = attrs

    def assess(self, session: Session, site: Site, as_of: datetime, now: datetime | None = None
               ) -> tuple[RiskAssessment, Alert | None]:
        self.ensure_exposure(session, site)
        rows = session.scalars(select(Observation).where(Observation.site_id == site.id,
                                                         Observation.observed_at <= as_of)).all()
        obs = [Obs(o.kind, o.sensor, o.observed_at, o.values or {}, o.quality) for o in rows]
        feats, conf = site_features(site.kind, obs, as_of, self.model.cfg, site.attrs or {})
        exps = session.scalars(select(SiteExposure).where(SiteExposure.site_id == site.id)).all()
        ex_cfg = self.model.cfg["exposure"]
        exposed = [ExposedAsset(e.asset_id, e.asset.kind, e.asset.name, e.asset.name_ne, e.path_distance_km,
                                e.offset_m, e.height_above_channel_m, e.travel_time_min) for e in exps]
        e_score, e_detail = exposure_score(exposed, ex_cfg["weights"], ex_cfg["scale"], ex_cfg["time_decay_min"])
        result = self.model.assess(site.kind, feats, e_score, conf)
        ra = RiskAssessment(site_id=site.id, assessed_at=as_of, level=result.level, score=result.score,
                            hazard=result.hazard, exposure=result.exposure, confidence=result.confidence,
                            indicators={**result.indicators, "_features": {k: v for k, v in feats.items() if v is not None},
                                        "_exposure": e_detail, "_needs_confirmation": result.needs_confirmation,
                                        "_dynamic": result.dynamic},
                            reasons=result.reasons, model_version=result.model_version)
        session.add(ra)
        session.flush()
        newest = site.latest_assessed_at is None or as_of >= site.latest_assessed_at
        # Missing measurements are not good news: keep the last measured level (and its date) on the map for a while.
        lower = RANK.get(result.level, 0) < RANK.get(site.latest_level, -1)
        old = site.latest_assessed_at is not None and as_of - site.latest_assessed_at > KEEP_LEVEL
        if newest and (result.evidence_current or not lower or old):
            site.latest_level, site.latest_score, site.latest_assessed_at = result.level, result.score, as_of
        alert = process_assessment(session, site, ra, result, llm=self.llm, settings=self.settings, now=now,
                                   dispatch=self.dispatch, simulate=self.simulate)
        return ra, alert

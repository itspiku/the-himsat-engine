"""Alert lifecycle: policy → composition → review/approval → dispatch → delivery tracking.

Three questions decide every step: what have people *received* (:func:`told_warning`), what has an officer approved that has
reached nobody yet (:func:`approved_unsent`), and what is *waiting* for an officer (:func:`waiting_draft`)? A draft that
nobody received never silences a new danger, and it never counts as a warning that needs an all-clear.

Alerts are saved first and sent afterwards (:func:`send_due`). An alert stays "approved" until it has reached somebody.
Every message is claimed in the database before it goes out and its result is committed at once, so a failing gateway or a
second process neither loses nor repeats it. One case cannot be known: a gateway that takes the message and does not
answer, or a process that dies at that moment. Such a message is repeated once.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta

from shapely.geometry import Point
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from himsat.alerts.channels import ChannelError, MaybeSent, Message, get_channels
from himsat.alerts.compose import compose
from himsat.alerts.facts import build_facts
from himsat.alerts.llm import LLMClient
from himsat.config import Settings, get_settings
from himsat.db.models import Alert, Asset, Delivery, RiskAssessment, Site, SiteExposure, Subscriber, utcnow
from himsat.db.session import session_scope
from himsat.geo.geometry import from_geojson
from himsat.risk.model import ALERT_MIN_DYNAMIC, RiskResult

log = logging.getLogger(__name__)

RANK = {"unknown": -1, "low": 0, "medium": 1, "high": 2}
COOLDOWN = {"high": timedelta(hours=24), "medium": timedelta(hours=72)}
EXPIRY = {"high": timedelta(hours=72), "medium": timedelta(days=7), "low": timedelta(days=2)}
CANCEL_HOLD = timedelta(days=7)  # after an officer cancels, new alerts for that site wait for review
RETRY_AFTER = [timedelta(minutes=m) for m in (5, 5, 10, 20, 40, 60)]  # then hourly, as long as the alert is in force
CLAIM_LOST = timedelta(minutes=10)  # a message still "sending" after this time: its process died
UNSURE_PAUSE = timedelta(minutes=30)
GOT_IT = ("sent", "unsure", "unconfirmed")  # unsure: no answer, repeated once; unconfirmed: still no answer, left alone
OPEN = ("failed", "sending", "pending", "skipped", "unsure")


def _expired(a: Alert, now: datetime) -> bool:
    return a.expires_at is not None and a.expires_at < now


def _stayed_dangerous(session: Session, site_id: int, since: datetime, until: datetime) -> bool:
    """No assessment between the two times was free of danger (low, or without observed change)."""
    rows = session.scalars(select(RiskAssessment).where(
        RiskAssessment.site_id == site_id, RiskAssessment.assessed_at > since, RiskAssessment.assessed_at < until))
    return all(r.level in ("medium", "high") and (r.indicators or {}).get("_dynamic", 1.0) >= ALERT_MIN_DYNAMIC
               for r in rows)


def _rank(a: Alert) -> float:
    """HIGH with little confidence is issued as MEDIUM, but it is more than a MEDIUM: an officer has to see it."""
    return 1.5 if a.level == "medium" and (a.facts or {}).get("needs_confirmation") else RANK[a.level]


def told_warning(session: Session, site_id: int) -> Alert | None:
    """The last warning that went out (also if it was cancelled later), unless an all-clear went out after it."""
    a = session.scalars(select(Alert).where(Alert.site_id == site_id, Alert.dispatched_at.is_not(None))
                        .order_by(Alert.dispatched_at.desc(), Alert.id.desc()).limit(1)).first()
    return None if a is None or a.kind == "all_clear" else a


def waiting_draft(session: Session, site_id: int) -> Alert | None:
    return session.scalars(select(Alert).where(Alert.site_id == site_id, Alert.status == "pending_review")
                           .order_by(Alert.issued_at.desc(), Alert.id.desc()).limit(1)).first()


def approved_unsent(session: Session, site_id: int) -> Alert | None:
    """Approved, but it has not reached anybody: sending is off, no channel is set up, or the gateway is down."""
    return session.scalars(select(Alert).where(Alert.site_id == site_id, Alert.status == "approved", Alert.dispatched_at.is_(None))
                           .order_by(Alert.issued_at.desc(), Alert.id.desc()).limit(1)).first()


@dataclass(frozen=True)
class Decision:
    kind: str  # alert | update | all_clear
    send: bool  # without review


def decide(result: RiskResult, now: datetime, *, told: Alert | None = None, draft: Alert | None = None,
           approved: Alert | None = None, stayed: bool = False, may_send: bool = False) -> Decision | None:
    """What this assessment calls for.

    ``told``: warning people received; ``draft``: alert waiting for review; ``approved``: alert on its way that nobody has
    received yet; ``stayed``: the site was dangerous all the time since ``told``; ``may_send``: policy and evidence allow sending this level without review.
    """
    lvl = result.level
    rank = 1.5 if result.needs_confirmation else RANK[lvl]

    def worse(than: Alert) -> bool:  # the same level again, materially worse, after the cooldown
        return now - than.issued_at >= COOLDOWN[lvl] and result.score >= float((than.facts or {}).get("score", 0.0)) + 0.1

    def covers(a: Alert | None) -> bool:  # an officer has it, or has approved it: no second one for the same danger
        return a is not None and a.kind != "all_clear" and not _expired(a, now) and _rank(a) >= rank and not worse(a)

    if lvl in ("medium", "high") and result.alertable:
        if covers(approved):
            return None
        known = told if told is not None and told.status != "cancelled" else None
        if known is None or rank > _rank(known):
            kind = "alert"
        elif _expired(known, now):
            kind = "update" if stayed else "alert"
            may_send = may_send and not stayed  # a renewal is for an officer to decide
        elif RANK[lvl] < RANK[known.level]:
            if not result.evidence_current or result.needs_confirmation:
                return None  # less certain is not less dangerous
            kind, may_send = "update", False
        elif worse(known):
            kind = "update"
        else:
            return None  # people know, and the warning is still in force
        if not may_send and covers(draft):
            return None
        return Decision(kind, may_send)
    # Low, or "potentially dangerous" without any observed change. People who were told to act must hear that it is
    # over, but missing data are not good news: without a valid comparison nothing is withdrawn.
    if told is not None and result.evidence_current and not (draft is not None and draft.kind == "all_clear"):
        return Decision("all_clear", False)
    return None


def _suppress_outdated(session: Session, site_id: int, result: RiskResult, replaced: bool) -> None:
    """Nobody should approve text that the newest measurements contradict, nor receive it if it has reached nobody yet."""
    danger = result.level in ("medium", "high") and result.alertable
    rank = 1.5 if result.needs_confirmation else RANK[result.level]
    for a in session.scalars(select(Alert).where(Alert.site_id == site_id, Alert.dispatched_at.is_(None),
                                                 Alert.status.in_(("pending_review", "approved")))).all():
        contradicted = a.kind == "all_clear" if danger else result.evidence_current and a.kind != "all_clear"
        if contradicted or (a.status == "pending_review" and (replaced or (danger and _rank(a) < rank))):
            # only if it is still what we read: an officer may approve it, or a message may get through, at this moment
            session.execute(update(Alert).where(Alert.id == a.id, Alert.status == a.status, Alert.dispatched_at.is_(None))
                            .values(status="suppressed").execution_options(synchronize_session=False))
            session.refresh(a)


def _recently_cancelled(session: Session, site_id: int, level: str, now: datetime) -> bool:
    return any(RANK[a.level] >= RANK[level] for a in session.scalars(select(Alert).where(
        Alert.site_id == site_id, Alert.status == "cancelled",
        func.coalesce(Alert.cancelled_at, Alert.issued_at) >= now - CANCEL_HOLD)))


def site_exposures(session: Session, site_id: int) -> list[dict]:
    rows = session.execute(
        select(SiteExposure, Asset).join(Asset, SiteExposure.asset_id == Asset.id)
        .where(SiteExposure.site_id == site_id).order_by(SiteExposure.travel_time_min)).all()
    return [{"asset_id": a.id, "kind": a.kind, "name": a.name, "name_ne": a.name_ne, "lon": a.lon, "lat": a.lat,
             "travel_time_min": e.travel_time_min, "path_distance_km": e.path_distance_km,
             "height_above_channel_m": e.height_above_channel_m} for e, a in rows]


def process_assessment(session: Session, site: Site, assessment: RiskAssessment, result: RiskResult, *,
                       llm: LLMClient | None, settings: Settings | None = None, now: datetime | None = None,
                       dispatch: bool = True, simulate: bool = False) -> Alert | None:
    """Create the alert this assessment calls for, if any. It is not sent here: see :func:`send_due`.

    ``simulate`` (hindcasts): nothing is sent, but every alert is marked as sent, as if an officer had approved it at once.
    So each danger counts once, and repeats and all-clears follow as in live use.
    """
    settings = settings or get_settings()
    now = now or utcnow()
    told, draft, approved = told_warning(session, site.id), waiting_draft(session, site.id), approved_unsent(session, site.id)
    may_send = ((simulate or (settings.dispatch_enabled and dispatch)) and result.level in settings.auto_dispatch_levels)
    may_send = (may_send and not result.needs_confirmation
                # old evidence (a new deployment, a worker that was down) is not a current warning
                and now - assessment.assessed_at <= EXPIRY[result.level]
                and not _recently_cancelled(session, site.id, result.level, now))
    stayed = told is not None and _stayed_dangerous(session, site.id, told.issued_at, assessment.assessed_at)
    todo = decide(result, now, told=told, draft=draft, approved=approved, stayed=stayed, may_send=may_send)
    _suppress_outdated(session, site.id, result, replaced=todo is not None)
    if todo is None:
        return None
    exposures = site_exposures(session, site.id)
    facts = build_facts(
        alert_kind=todo.kind, level=result.level, previous_level=told.level if told else None, site=site,
        reasons=result.reasons, exposures=exposures, evidence_time=assessment.assessed_at,
        needs_confirmation=result.needs_confirmation, hotline=settings.emergency_hotline,
        base_url=settings.public_base_url)
    comp = compose(facts, llm, languages=tuple(settings.llm_languages))
    replaces = told or draft
    alert = Alert(
        site_id=site.id, assessment_id=assessment.id, level=result.level, kind=todo.kind,
        status="approved" if todo.send else "pending_review", issued_at=assessment.assessed_at, created_at=now,
        expires_at=assessment.assessed_at + EXPIRY[result.level],
        approved_by="policy:auto" if todo.send else None, approved_at=now if todo.send else None,
        generator=comp.generator, validation=comp.validation,
        facts={**facts.to_dict(), "score": result.score, "hazard": result.hazard, "exposure": result.exposure,
               "confidence": result.confidence},
        supersedes_id=replaces.id if replaces else None, **comp.texts,
    )
    if simulate:
        alert.status, alert.dispatched_at = "dispatched", now
        alert.approved_by = "policy:auto (simulated)" if todo.send else "officer (assumed)"
    session.add(alert)
    session.flush()
    log.warning("ALERT %s %s %s for %s (%s) via %s", alert.id, todo.kind, result.level.upper(), site.code, alert.status,
                comp.generator)
    return alert


def _subscriber_matches(sub: Subscriber, alert: Alert, site: Site, exposures: list[dict]) -> bool:
    if not sub.active:
        return False
    if alert.kind != "all_clear" and RANK.get(alert.level, 0) < RANK.get(sub.min_level, 1):
        return False
    if sub.aoi_ids and site.aoi_id not in sub.aoi_ids:
        return False
    if sub.site_ids and site.id not in sub.site_ids and site.code not in sub.site_ids:
        return False
    if sub.geom:
        area = from_geojson(sub.geom)
        pts = [Point(site.lon, site.lat)] + [Point(e["lon"], e["lat"]) for e in exposures]
        if area is None or not any(area.intersects(p) for p in pts):
            return False
    return True


def select_recipients(session: Session, alert: Alert, site: Site) -> list[Subscriber]:
    exposures = site_exposures(session, site.id)
    subs = session.scalars(select(Subscriber).where(Subscriber.active.is_(True))).all()
    if alert.kind == "all_clear":  # for those who were warned since the last one, whatever their settings are today
        last = session.scalar(select(func.max(Alert.dispatched_at)).where(
            Alert.site_id == site.id, Alert.kind == "all_clear", Alert.id != alert.id))
        warned = select(Delivery.subscriber_id).join(Alert, Delivery.alert_id == Alert.id).where(
            Alert.site_id == site.id, Alert.kind != "all_clear", Delivery.status.in_((*GOT_IT, "sending")))
        told = set(session.scalars(warned if last is None else warned.where(Alert.dispatched_at > last)))
        return [s for s in subs if s.id in told]
    return [s for s in subs if _subscriber_matches(s, alert, site, exposures)]


def _message_for(alert: Alert, lang: str, cap_url: str) -> Message:
    if lang == "en":
        subject, text, sms = alert.title_en, alert.body_en, alert.sms_en
    elif lang == "ne":
        subject, text, sms = alert.title_ne, alert.body_ne, alert.sms_ne
    else:
        subject = f"{alert.title_ne} / {alert.title_en}"
        text = f"{alert.body_ne}\n\n———\n\n{alert.body_en}"
        sms = alert.sms_ne
    payload = {
        "id": alert.uid, "level": alert.level, "kind": alert.kind, "status": alert.status,
        "issued_at": alert.issued_at.isoformat(), "expires_at": alert.expires_at.isoformat() if alert.expires_at else None,
        "site": {k: alert.facts.get(k) for k in ("site_code", "site_name_en", "site_name_ne", "site_kind", "lat", "lon")},
        "title_en": alert.title_en, "title_ne": alert.title_ne, "body_en": alert.body_en, "body_ne": alert.body_ne,
        "sms_en": alert.sms_en, "sms_ne": alert.sms_ne, "cap_url": cap_url,
        "exposed": alert.facts.get("exposed", []), "reasons": alert.facts.get("reasons", []),
    }
    return Message(subject, text, sms, payload)


def _messages(sub: Subscriber) -> list[tuple[str, str, str]]:
    """(name of the delivery, channel, language). Two languages by SMS are two messages, each repeated on its own."""
    out = []
    for ch in sub.channels or []:
        if ch == "sms" and sub.language == "both":
            out += [("sms:ne", "sms", "ne"), ("sms:en", "sms", "en")]
        else:
            out.append((ch, ch, sub.language))
    return out


def _write(session: Session, *statements) -> None:
    """Commit what has happened outside. SQLite is locked while a scene is processed, so this waits instead of giving up."""
    give_up = time.monotonic() + 0.8 * CLAIM_LOST.total_seconds()
    while True:
        try:
            for q in statements:
                session.execute(q.execution_options(synchronize_session=False))
            session.commit()
            return
        except OperationalError as e:
            session.rollback()
            if time.monotonic() > give_up:
                raise
            log.warning("the database is busy, trying again: %s", str(e)[:120])
            time.sleep(1)


def _claim(session: Session, alert_id: int, sub_id: int, name: str, now: datetime, only_failed: bool, force: bool,
           skip: str | None) -> tuple[Delivery, str] | None:
    """Reserve one message for this process: its record and its state before. None if it is sent, being sent, or not due.

    ``skip``: why it cannot be sent at all. This is only noted, so that the officer sees it and a later try can send it.
    """
    d = session.scalars(select(Delivery).where(Delivery.alert_id == alert_id, Delivery.subscriber_id == sub_id,
                                               Delivery.channel == name).execution_options(populate_existing=True)).first()
    if d is None:
        if only_failed:
            return None
        d = Delivery(alert_id=alert_id, subscriber_id=sub_id, channel=name, status="skipped" if skip else "sending",
                     attempts=0 if skip else 1, last_error=skip, updated_at=now)
        session.add(d)
        try:
            session.commit()
        except IntegrityError:  # another process was faster
            session.rollback()
            return None
        return (d, "new") if not skip else None
    if skip:
        return None
    waited, was = now - d.updated_at, d.status
    due = {"sending": waited >= CLAIM_LOST, "pending": True, "skipped": True, "unsure": waited >= UNSURE_PAUSE,
           "failed": force or waited >= RETRY_AFTER[min(max(d.attempts, 1), len(RETRY_AFTER)) - 1]}.get(was, False)
    if not due:
        return None
    got = session.execute(update(Delivery).where(Delivery.id == d.id, Delivery.status == was, Delivery.attempts == d.attempts)
                          .values(status="sending", attempts=d.attempts + 1, updated_at=now)
                          .execution_options(synchronize_session=False)).rowcount
    session.commit()
    return (d, was) if got == 1 else None


def dispatch_alert(session: Session, alert: Alert, settings: Settings | None = None, *, only_failed: bool = False,
                   force: bool = False, now: datetime | None = None) -> dict:
    """Send an approved alert to all matching subscribers. It becomes "dispatched" once somebody has it.

    ``only_failed`` repeats what has not arrived and contacts nobody new; ``force`` does so without waiting for the next try.
    """
    settings = settings or get_settings()
    if alert.status not in ("approved", "dispatched"):
        raise ValueError(f"alert {alert.id} is {alert.status}, not approved")
    alert_id, site = alert.id, session.get(Site, alert.site_id)
    channels = get_channels(settings)
    cap_url = f"{settings.public_base_url.rstrip('/')}/api/alerts/{alert.uid}/cap.xml"
    stats = {"sent": 0, "failed": 0, "skipped": 0, "unsure": 0}

    def in_force() -> bool:
        return session.scalar(select(Alert.status).where(Alert.id == alert_id)) in ("approved", "dispatched")

    messages = [(sub.id, m, {"sms": sub.phone, "email": sub.email, "webhook": sub.webhook_url}.get(m[1]))
                for sub in select_recipients(session, alert, site) for m in _messages(sub)]
    for sub_id, (name, ch_name, lang), to in messages:
        ch = channels.get(ch_name)
        skip = (f"{ch_name} is not set up" if ch is None or not getattr(ch, "available", False)
                else None if to else f"the subscriber has no {ch_name} address")
        if skip:
            stats["skipped"] += 1
        elif not in_force():
            log.warning("alert %s was withdrawn while it was being sent", alert_id)
            break
        claimed = _claim(session, alert_id, sub_id, name, now or utcnow(), only_failed, force, skip)
        if claimed is None:
            continue
        d, was = claimed
        try:
            ref = ch.send(to, _message_for(alert, lang, cap_url))
            result, key = {"status": "sent", "provider_ref": str(ref)[:200], "sent_at": now or utcnow(), "last_error": None}, "sent"
        except Exception as e:  # one subscriber's problem must never stop the others
            maybe = isinstance(e, MaybeSent)
            result = {"status": "failed" if not maybe else "unconfirmed" if was in ("unsure", "sending") else "unsure",
                      "last_error": f"{'' if isinstance(e, ChannelError) else type(e).__name__ + ': '}{e}"[:1000]}
            key = "unsure" if maybe else "failed"
            log.error("delivery %s alert=%s sub=%s %s: %s", result["status"], alert_id, sub_id, name, result["last_error"])
        stats[key] += 1
        at = now or utcnow()
        writes = [update(Delivery).where(Delivery.id == d.id).values(**result, updated_at=at)]
        if result["status"] in GOT_IT:  # from this moment on somebody knows, whatever happens to the rest
            writes.append(update(Alert).where(Alert.id == alert_id, Alert.dispatched_at.is_(None)).values(dispatched_at=at))
        _write(session, *writes)

    def count(states: tuple[str, ...]) -> int:
        return session.scalar(select(func.count()).select_from(Delivery).where(Delivery.alert_id == alert_id, Delivery.status.in_(states)))

    if count(GOT_IT) or not count(OPEN):  # nobody to send it to: it is public on the map and in the CAP feed
        _write(session, update(Alert).where(Alert.id == alert_id, Alert.status == "approved")
               .values(status="dispatched", dispatched_at=func.coalesce(Alert.dispatched_at, now or utcnow())))
    else:
        log.error("alert %s has reached nobody yet: %s", alert_id, stats)
    session.refresh(alert)
    log.info("dispatched alert %s: %s", alert_id, stats)
    return stats


def redispatch_alert(session: Session, alert: Alert, settings: Settings | None = None, now: datetime | None = None) -> dict:
    """An officer asks for another try. The same conditions hold as for :func:`send_due`."""
    settings, at = settings or get_settings(), now or utcnow()
    if not settings.dispatch_enabled:
        raise ValueError("sending is switched off (HIMSAT_DISPATCH_ENABLED)")
    if _expired(alert, at):
        raise ValueError(f"alert {alert.id} ran out on {alert.expires_at:%Y-%m-%d %H:%M} UTC")
    if alert.dispatched_at is not None and session.scalar(select(Alert.id).where(
            Alert.site_id == alert.site_id, Alert.dispatched_at > alert.dispatched_at).limit(1)):
        raise ValueError(f"something newer than alert {alert.id} has gone out for this site")
    return dispatch_alert(session, alert, settings, force=True, now=now)


def send_due(db_url: str | None = None, settings: Settings | None = None, now: datetime | None = None, force: bool = False) -> dict:
    """Send every approved alert that has reached nobody, and repeat what has not arrived of alerts still in force.

    Runs after each scene and between monitoring cycles. Each alert has its own transaction. A warning is not repeated once
    something newer has gone out for the same site, and an all-clear not once a new danger has been seen there.
    """
    settings = settings or get_settings()
    total = {"sent": 0, "failed": 0, "skipped": 0, "unsure": 0}
    if not settings.dispatch_enabled:
        return total
    at = now or utcnow()
    with session_scope(db_url) as s:
        due = []
        for a in s.scalars(select(Alert).where(Alert.status == "approved").order_by(Alert.id)).all():
            if not _expired(a, at):
                due.append((a.id, False))
                continue
            s.execute(update(Alert).where(Alert.id == a.id, Alert.status == "approved")
                      .values(status="suppressed" if a.dispatched_at is None else "dispatched")
                      .execution_options(synchronize_session=False))
            if a.dispatched_at is None:
                log.error("alert %s ran out before it reached anybody", a.id)
        latest = dict(s.execute(select(Alert.site_id, func.max(Alert.dispatched_at)).group_by(Alert.site_id)).all())
        danger = dict(s.execute(select(Alert.site_id, func.max(Alert.issued_at)).where(
            Alert.kind != "all_clear", Alert.status.in_(("pending_review", "approved"))).group_by(Alert.site_id)).all())
        open_ = select(Delivery.alert_id).where(Delivery.status.in_(OPEN))
        for a in s.scalars(select(Alert).where(Alert.status == "dispatched", Alert.id.in_(open_)).order_by(Alert.id)):
            over = a.kind == "all_clear" and a.site_id in danger and danger[a.site_id] > a.issued_at
            if not _expired(a, at) and a.dispatched_at >= latest[a.site_id] and not over:
                due.append((a.id, True))
    for alert_id, only_failed in due:
        try:
            with session_scope(db_url) as s:
                stats = dispatch_alert(s, s.get(Alert, alert_id), settings, only_failed=only_failed, force=force, now=now)
            total = {k: total[k] + stats[k] for k in total}
        except Exception:
            log.exception("sending alert %s failed", alert_id)
            total["failed"] += 1
    return total


def approve_alert(session: Session, alert: Alert, user: str, settings: Settings | None = None, now: datetime | None = None,
                  old_evidence: bool = False) -> dict:
    """``old_evidence``: the officer knows that the alert has run out and sends it all the same. It then counts from today."""
    at = now or utcnow()
    if alert.status != "pending_review":
        raise ValueError(f"alert {alert.id} is {alert.status}")
    values = {"status": "approved", "approved_by": user, "approved_at": at}
    if _expired(alert, at) or alert.kind == "all_clear":
        if alert.kind != "all_clear" and not old_evidence:
            raise ValueError(f"alert {alert.id} ran out on {alert.expires_at:%Y-%m-%d %H:%M} UTC. Its evidence is old: check the site, "
                             "then approve it as old evidence or cancel it")
        values["expires_at"] = at + EXPIRY["low" if alert.kind == "all_clear" else alert.level]
    got = session.execute(update(Alert).where(Alert.id == alert.id, Alert.status == "pending_review").values(**values)
                          .execution_options(synchronize_session=False)).rowcount
    session.commit()
    session.refresh(alert)
    if got != 1:
        raise ValueError(f"alert {alert.id} is {alert.status}")
    settings = settings or get_settings()
    if settings.dispatch_enabled:
        return dispatch_alert(session, alert, settings, now=now)
    return {"sent": 0, "failed": 0, "skipped": 0, "unsure": 0, "note": "dispatch disabled"}


def cancel_alert(session: Session, alert: Alert, user: str, now: datetime | None = None) -> None:
    """People who already received it keep it: ``dispatched_at`` stays, so an all-clear will follow."""
    session.execute(update(Alert).where(Alert.id == alert.id, Alert.status != "cancelled")
                    .values(status="cancelled", cancelled_at=now or utcnow(), approved_by=func.coalesce(Alert.approved_by, user))
                    .execution_options(synchronize_session=False))
    session.flush()
    session.refresh(alert)

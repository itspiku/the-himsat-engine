"""When a warning is repeated, renewed, withdrawn or held back. Each case once silenced or falsified an alert."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from sqlalchemy import select

from himsat.alerts.channels import ChannelError, Message, SmsChannel
from himsat.alerts.llm import LLMClient, LLMError
from himsat.alerts.service import approve_alert, cancel_alert, dispatch_alert, process_assessment, send_due
from himsat.config import Settings
from himsat.db.models import AOI, Alert, Delivery, RiskAssessment, Site, Subscriber
from himsat.risk.features import Obs, ice_features
from himsat.risk.model import RiskModel, load_risk_config, ramp

T = datetime(2026, 8, 24, 6, tzinfo=UTC)
HOOK = "https://hook.example.org/a"
S = Settings(_env_file=None, llm_backend="none", auto_dispatch_levels=["high"])
HIGH = {"velocity_ratio": 5.0, "velocity_trend": 4}
MEDIUM = {"velocity_ratio": 3.2}


@pytest.fixture
def site(session):
    session.add(AOI(id="a", name="A"))
    x = Site(code="A-S0001", aoi_id="a", kind="slope", name="Slope", name_ne="भिर", lon=85.5, lat=28.3)
    session.add_all([x, Subscriber(name="RM", language="en", webhook_url=HOOK, channels=["webhook"], min_level="medium")])
    session.commit()
    return x


def assess(session, site, feats, day, *, now=None, send=True, current=1.0, kind="slope", dispatch=True):
    """Assess the site ``day`` days after T, 6 hours after the image; send whatever is approved."""
    at = T + timedelta(days=day)
    r = RiskModel().assess(kind, {**feats, "evidence_current": current}, 0.9, 0.8)
    ra = RiskAssessment(site_id=site.id, assessed_at=at, level=r.level, score=r.score, hazard=r.hazard,
                        exposure=r.exposure, confidence=r.confidence, indicators={"_dynamic": r.dynamic})
    session.add(ra)
    session.flush()
    a = process_assessment(session, site, ra, r, llm=None, settings=S, now=now or at + timedelta(hours=6), dispatch=dispatch)
    session.commit()
    if send and a is not None and a.status == "approved":
        with respx.mock:
            respx.post(HOOK).mock(return_value=httpx.Response(200))
            dispatch_alert(session, a, S, now=at + timedelta(hours=6))
    return a


def test_nothing_goes_out_without_an_officer_by_default(session, site):
    r = RiskModel().assess("slope", {**HIGH, "evidence_current": 1.0}, 0.9, 0.8)
    ra = RiskAssessment(site_id=site.id, assessed_at=T, level=r.level, score=r.score, hazard=r.hazard, exposure=r.exposure,
                        confidence=r.confidence, indicators={"_dynamic": r.dynamic})
    session.add(ra)
    session.flush()
    a = process_assessment(session, site, ra, r, llm=None, settings=Settings(_env_file=None, llm_backend="none"), now=T)
    assert (a.level, a.status) == ("high", "pending_review")


def test_an_old_unsent_alert_does_not_silence_a_new_danger(session, site):
    old = assess(session, site, HIGH, 0, dispatch=False)  # a backfill
    assert old.status == "pending_review"
    assert assess(session, site, {}, 100) is None  # nobody was told, so nothing to withdraw
    new = assess(session, site, HIGH, 300)
    assert new.kind == "alert" and new.status == "dispatched" and old.status == "suppressed"


def test_a_danger_that_persists_is_renewed_but_not_sent_automatically(session, site):
    first = assess(session, site, HIGH, 0)
    assert first.status == "dispatched"
    assert assess(session, site, HIGH, 2) is None  # still in force
    again = assess(session, site, HIGH, 4)  # the first has run out and the site never calmed down
    assert (again.kind, again.status) == ("update", "pending_review")


def test_people_who_were_warned_get_an_all_clear(session, site):
    assess(session, site, HIGH, 0)
    update = assess(session, site, MEDIUM, 2)
    assert (update.kind, update.status) == ("update", "pending_review")
    clear = assess(session, site, {}, 4)  # the unreviewed update must not hide the warning that went out
    assert (clear.kind, clear.status) == ("all_clear", "pending_review") and update.status == "suppressed"
    assert assess(session, site, {}, 6) is None  # drafted once
    assert assess(session, site, HIGH, 40).kind == "alert"


def test_an_unsent_draft_never_holds_back_a_current_warning(session, site):
    assert assess(session, site, HIGH, 0, now=T + timedelta(days=5)).status == "pending_review"  # the worker was down
    assert assess(session, site, HIGH, 5).status == "dispatched"


def test_a_level_that_wavers_does_not_repeat_the_warning(session, site):
    sent = [assess(session, site, HIGH if k % 2 == 0 else MEDIUM, k / 2) for k in range(6)]
    assert [a.status for a in sent if a is not None and a.level == "high"] == ["dispatched"]
    assert session.scalars(select(Alert).where(Alert.status == "pending_review")).first() is not None  # the last MEDIUM
    assert assess(session, site, HIGH, 2.6) is None  # still in force
    assert session.scalars(select(Alert).where(Alert.status == "pending_review")).first() is None  # outdated: HIGH again


def test_a_high_draft_is_not_replaced_by_something_weaker(session, site):
    a = assess(session, site, HIGH, 0, dispatch=False)
    assert assess(session, site, MEDIUM, 1, dispatch=False) is None and a.status == "pending_review"
    assess(session, site, {}, 2, dispatch=False)
    assert a.status == "suppressed"  # measured calm: nobody should send it now


def test_expired_warnings_cannot_be_approved(session, site):
    a = assess(session, site, HIGH, 0, dispatch=False)
    with pytest.raises(ValueError, match="ran out"):
        approve_alert(session, a, "officer", S, now=T + timedelta(days=30))
    assert a.status == "pending_review"


def test_a_medium_warning_at_a_dangerous_lake_gets_its_all_clear(session, site):
    site.kind = "glacial_lake"
    static = {"lake_area_km2": 0.5, "glacier_contact_m": 300, "steep_walls_deg": 35}
    a = assess(session, site, {**static, "lake_growth_recent_pct": 15}, 0, kind="glacial_lake")
    assert (a.level, a.status) == ("medium", "pending_review")
    with respx.mock:
        respx.post(HOOK).mock(return_value=httpx.Response(200))
        approve_alert(session, a, "officer", S, now=T + timedelta(hours=8))
    clear = assess(session, site, static, 10, kind="glacial_lake")  # still a dangerous lake, but it stopped growing
    assert (clear.kind, clear.level, clear.supersedes_id) == ("all_clear", "medium", a.id)


def test_a_warned_lake_that_stops_growing_gets_an_all_clear(session, site):
    site.kind = "glacial_lake"
    static = {"lake_area_km2": 0.8, "glacier_contact_m": 10, "steep_walls_deg": 50}
    assert assess(session, site, {**static, "lake_growth_recent_pct": 40}, 0, kind="glacial_lake").level == "high"
    clear = assess(session, site, static, 10, kind="glacial_lake")
    assert clear.kind == "all_clear" and clear.level == "medium"


def test_missing_measurements_are_not_an_all_clear(session, site):
    assess(session, site, HIGH, 0)
    assert assess(session, site, {}, 18, current=0.0) is None
    assert assess(session, site, {}, 20).kind == "all_clear"


def test_old_evidence_is_not_sent_as_a_current_warning(session, site):
    a = assess(session, site, HIGH, 0, now=T + timedelta(days=100))
    assert a.level == "high" and a.status == "pending_review"


def test_after_a_cancelled_alert_the_next_one_waits_for_review(session, site):
    a = assess(session, site, HIGH, 0)
    cancel_alert(session, a, "officer")
    session.commit()
    assert assess(session, site, HIGH, 0.5).status == "pending_review"
    assert assess(session, site, {}, 2).kind == "all_clear"  # the cancelled warning had reached people
    assert assess(session, site, HIGH, 30).status == "dispatched"


def test_retry_repeats_only_failed_deliveries_of_alerts_in_force(session, site, db_url):
    session.add(Subscriber(name="Other", language="en", webhook_url="https://hook.example.org/b", channels=["webhook"],
                           min_level="medium"))
    session.commit()
    a = assess(session, site, HIGH, 0, send=False)
    with respx.mock:
        respx.post(HOOK).mock(return_value=httpx.Response(200))
        respx.post("https://hook.example.org/b").mock(side_effect=httpx.ConnectError("down"))
        assert send_due(db_url, S, now=T + timedelta(hours=7)) == {"sent": 1, "failed": 1, "skipped": 0}
    session.add(Subscriber(name="New", language="en", webhook_url="https://hook.example.org/new", channels=["webhook"]))
    session.commit()
    with respx.mock:  # any other request would fail the test
        b = respx.post("https://hook.example.org/b").mock(return_value=httpx.Response(200))
        assert send_due(db_url, S, now=T + timedelta(hours=8))["sent"] == 1 and b.call_count == 1
        assert send_due(db_url, S, now=T + timedelta(hours=9))["sent"] == 0
    session.expire_all()
    d = session.scalars(select(Delivery).where(Delivery.alert_id == a.id)).first()
    d.status = "failed"
    session.commit()
    assert send_due(db_url, S, now=T + timedelta(days=9)) == {"sent": 0, "failed": 0, "skipped": 0}  # it has run out
    cancel_alert(session, session.get(Alert, a.id), "officer")
    session.commit()
    assert send_due(db_url, S, now=T + timedelta(hours=9)) == {"sent": 0, "failed": 0, "skipped": 0}


def _two(session, db_url, site, **kw):
    session.add(Subscriber(name="SMS", language=kw.get("language", "en"), phone="1", channels=["sms"], min_level="medium"))
    session.commit()
    a = assess(session, site, HIGH, 0, send=False)
    return a, S.model_copy(update={"sms_provider": "sparrow", "sparrow_token": "t", "sparrow_from": "f",
                                   "sparrow_url": "https://sms.example.org/"})


def test_a_gateway_that_is_down_for_hours_loses_nothing(session, site, db_url):
    a, s = _two(session, db_url, site)
    start = T + timedelta(hours=7)
    with respx.mock:
        respx.post(HOOK).mock(return_value=httpx.Response(200))
        sms = respx.post("https://sms.example.org/").mock(side_effect=httpx.ConnectError("down"))
        for k in range(12 * 20):  # every five minutes for 20 hours, as `himsat watch` does
            send_due(db_url, s, now=start + timedelta(minutes=5 * k))
        assert 20 <= sms.call_count <= 30  # with growing pauses
        sms.mock(side_effect=None, return_value=httpx.Response(200))
        for k in range(13):
            send_due(db_url, s, now=start + timedelta(hours=20, minutes=5 * k))
    session.expire_all()
    assert {d.status for d in session.scalars(select(Delivery).where(Delivery.alert_id == a.id))} == {"sent"}


def test_only_the_missing_language_is_repeated(session, site, db_url):
    _, s = _two(session, db_url, site, language="both")
    texts = []

    def gateway(request):
        texts.append(request.content.decode())
        return httpx.Response(200 if len(texts) != 2 else 500)

    with respx.mock:
        respx.post(HOOK).mock(return_value=httpx.Response(200))
        respx.post("https://sms.example.org/").mock(side_effect=gateway)
        send_due(db_url, s, now=T + timedelta(hours=7))
        send_due(db_url, s, now=T + timedelta(hours=8))
        send_due(db_url, s, now=T + timedelta(hours=9))
    assert len(texts) == 3 and texts[1] == texts[2] != texts[0]


def test_a_warning_is_not_repeated_after_its_all_clear(session, site, db_url):
    session.add(Subscriber(name="Other", language="en", webhook_url="https://hook.example.org/b", channels=["webhook"], min_level="medium"))
    session.commit()
    a = assess(session, site, HIGH, 0, send=False)
    with respx.mock:
        respx.post(HOOK).mock(return_value=httpx.Response(200))
        b = respx.post("https://hook.example.org/b").mock(side_effect=httpx.ConnectError("down"))
        send_due(db_url, S, now=T + timedelta(hours=7))
        clear = assess(session, site, {}, 1)
        assert clear.supersedes_id == a.id
        b.mock(side_effect=None, return_value=httpx.Response(200))
        approve_alert(session, clear, "officer", S, now=T + timedelta(hours=31))
        calls = b.call_count
        send_due(db_url, S, now=T + timedelta(hours=40))
        assert b.call_count == calls  # the HIGH warning is over


def test_cancelling_stops_the_sending(session, site, db_url):
    from himsat.db.session import session_scope

    session.add_all(Subscriber(name=f"S{k}", language="en", webhook_url=f"https://hook.example.org/{k}", channels=["webhook"],
                               min_level="medium") for k in range(5))
    session.commit()
    a = assess(session, site, HIGH, 0, send=False)

    def officer_cancels(request):
        with session_scope(db_url) as other:
            cancel_alert(other, other.get(Alert, a.id), "officer")
        return httpx.Response(200)

    with respx.mock:
        route = respx.post(url__startswith="https://hook.example.org/").mock(side_effect=officer_cancels)
        send_due(db_url, S, now=T + timedelta(hours=7))
        assert route.call_count == 1
    session.expire_all()
    a = session.get(Alert, a.id)
    assert a.status == "cancelled" and a.dispatched_at is not None  # one person knows: an all-clear will follow


def test_two_processes_do_not_send_the_same_message_twice(session, site, db_url):
    from himsat.db.session import session_scope

    a = assess(session, site, HIGH, 0, send=False)
    nested = []

    def while_sending(request):
        if not nested:  # a second process starts while the first one is still talking to the gateway
            nested.append(1)
            with session_scope(db_url) as other:
                nested.append(dispatch_alert(other, other.get(Alert, a.id), S, now=T + timedelta(hours=7)))
        return httpx.Response(200)

    with respx.mock:
        route = respx.post(HOOK).mock(side_effect=while_sending)
        send_due(db_url, S, now=T + timedelta(hours=7))
        assert route.call_count == 1 and nested[1]["sent"] == 0


def test_hindcasts_behave_as_if_high_alerts_had_been_sent(session, site):
    def step(day, feats):
        at = T + timedelta(days=day)
        r = RiskModel().assess("slope", {**feats, "evidence_current": 1.0}, 0.9, 0.8)
        ra = RiskAssessment(site_id=site.id, assessed_at=at, level=r.level, score=r.score, hazard=r.hazard, exposure=r.exposure,
                            confidence=r.confidence, indicators={"_dynamic": r.dynamic})
        session.add(ra)
        session.flush()
        return process_assessment(session, site, ra, r, llm=None, settings=S.model_copy(update={"dispatch_enabled": False}),
                                  now=at + timedelta(hours=6), dispatch=False, simulate=True)

    assert step(0, HIGH).status == "dispatched"  # nothing is sent: no channel is touched in this test
    assert step(2, HIGH) is None and step(4, HIGH).kind == "update" and step(5, {}).kind == "all_clear"
    assert session.scalars(select(Delivery)).first() is None


@respx.mock
def test_sms_problems_are_channel_errors():
    s = Settings(_env_file=None, sms_provider="sparrow", sparrow_token="t", sparrow_from="f", sparrow_url="https://sms.example.org/")
    for effect in ({"side_effect": httpx.ReadTimeout("slow")},
                   {"return_value": httpx.Response(200, text="oops", headers={"content-type": "application/json"})}):
        respx.post("https://sms.example.org/").mock(**effect)
        with pytest.raises(ChannelError):
            SmsChannel(s).send("1", Message("a", "b", "c", {}))


@respx.mock
def test_an_empty_llm_reply_is_an_llm_error():
    respx.post("http://llm.test/v1/chat/completions").mock(
        return_value=httpx.Response(200, json={"choices": [{"message": {"content": None}}]}))
    with pytest.raises(LLMError):
        LLMClient("http://llm.test/v1", "m").chat_json("s", "u")


def _pair(day, ref_days, v, kind="velocity"):
    return Obs(kind, "S1", T + timedelta(days=day), {"v_down_median": v, "v_down_se": 0.01, "coverage": 1.0, "n_points": 20,
                                                     "dt_days": ref_days})


def test_three_pairs_of_one_image_are_one_measurement():
    base = [_pair(-60 + 4 * i, 12, 0.02 + 0.002 * (i % 3)) for i in range(8)]
    one = base + [_pair(0, d, 0.2) for d in (12, 24, 36)]
    cfg = load_risk_config()
    assert ice_features(one, T, cfg, {})[0]["velocity_trend"] == 1.0
    three = base + [_pair(d, 12, 0.2) for d in (-10, -5, 0)]
    assert ice_features(three, T, cfg, {})[0]["velocity_trend"] == 3.0


def test_one_scar_seen_from_three_orbits_counts_once():
    scar = [Obs("sar_change", "S1", T - timedelta(days=d), {"area_m2": 3e5}) for d in (0, 3, 6)]
    feats, _ = ice_features(scar, T, load_risk_config(), {})
    assert feats["sar_change_km2"] == pytest.approx(0.3) and feats["evidence_current"] == 0.0


def test_missing_values_are_not_maximum_hazard():
    assert ramp(float("nan"), 1.5, 4.0) == 0.0

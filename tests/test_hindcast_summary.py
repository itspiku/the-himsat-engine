from datetime import UTC, datetime, timedelta

from himsat.pipeline.hindcast import render_markdown, summarize

EVENT = datetime(2026, 8, 26, 2, 0, tzinfo=UTC)


def _site(code, km, level="medium"):
    return {"code": code, "distance_to_event_km": km,
            "max_pre_event": {"level": level, "score": 0.5, "at": EVENT, "reasons": []} if level else None}


def _alert(site, hours_before, level="medium", kind="alert"):
    at = EVENT - timedelta(hours=hours_before)
    return {"id": 1, "site": site, "level": level, "kind": kind, "evidence_at": at, "available_at": at,
            "lead_time_h": hours_before, "pre_event": hours_before > 0, "title_en": "", "title_ne": "",
            "body_en": "", "body_ne": "", "generator": "template"}


def test_summary_separates_warning_from_false_alarms():
    sites = [_site("G1", 0.8), _site("G2", 12.0, "high"), _site("L1", 1.5, None)]
    alerts = [_alert("G1", 44.6), _alert("G1", 900),  # second one: too early to count as this warning
              _alert("G2", 100, "high"), _alert("G2", -10, "high"), _alert("G1", 5, kind="all_clear")]
    events = [{"kind": "mass_movement", "at": EVENT + timedelta(hours=26), "confidence": 0.9, "distance_to_event_km": 1.0},
              {"kind": "mass_movement", "at": EVENT + timedelta(hours=2), "confidence": 0.5, "distance_to_event_km": 1.0}]
    s = summarize(sites, alerts, events, EVENT, {"G1"})
    assert s["warned_before_event"] and s["first_warning_lead_time_h"] == 44.6 and s["first_warning_level"] == "medium"
    assert s["max_pre_event_level_near_source"] == "medium"
    assert s["pre_event_alerts_elsewhere"] == 2
    assert s["pre_event_alerts_elsewhere_by_level"] == {"medium": 1, "high": 1}
    assert s["post_event_detection_h"] == 26.0


def test_summary_reports_a_miss():
    s = summarize([_site("G1", 0.8, "low")], [_alert("G9", 30)], [], EVENT, {"G1"})
    assert not s["warned_before_event"] and s["first_warning_lead_time_h"] is None
    assert s["max_pre_event_level_near_source"] == "low" and s["post_event_detection_h"] is None


def test_detections_after_the_event_name_the_sensor_and_the_background_rate():
    def ev(sensor, hours, area, conf=0.9, km=1.0):
        return {"kind": "mass_movement", "sensor": sensor, "at": EVENT + timedelta(hours=hours), "confidence": conf,
                "distance_to_event_km": km, "area_km2": area}

    events = [ev("S2", 26, 0.08), ev("S1", 58, 0.9), ev("S1", 58, 1.9), ev("S1", 100, 0.3), ev("S1", 58, 9, km=8.0),
              ev("S1", -300, 0.5), ev("S1", -300, 0.6), ev("S1", -600, 0.2), ev("S1", -900, 5.0, conf=0.6),
              ev("S1", 58, 0.1, km=0.0)]
    passes = [("S1", EVENT + timedelta(hours=h)) for h in (-900, -600, -300, -100, 58, 100)]
    passes += [("S2", EVENT + timedelta(hours=h)) for h in (-50, 26)]
    s = summarize([], [], events, EVENT, set(), passes=passes)
    assert s["post_event_detection_h"] == 26.0
    optical, radar = s["post_event_detections"]
    assert optical == {"sensor": "S2", "hours": 26.0, "patches": 1, "area_km2": 0.08, "earlier_passes": 1,
                       "earlier_passes_with_detection": 0, "largest_earlier_area_km2": 0.0}
    assert radar == {"sensor": "S1", "hours": 58.0, "patches": 3, "area_km2": 2.9, "earlier_passes": 4,
                     "earlier_passes_with_detection": 2, "largest_earlier_area_km2": 1.1}
    r = {"aoi": {"name": "Test"}, "period": [EVENT, EVENT], "event_time": EVENT, "event_lonlat": [85.5, 28.3],
         "scenes": {"S1": 6, "S2": 2, "skipped": 0, "failed": 0}, "sites": [], "focus_sites": [], "alerts": [],
         "change_events": [], "summary": s}
    md = render_markdown(r)
    assert "optical (Sentinel-2):** image taken 26 h after it, 1 patch," in md
    assert "radar (Sentinel-1):** image taken 58 h after it, 3 patches" in md and "2 of 4 earlier passes" in md


def test_summary_without_event_counts_alerts():
    assert summarize([], [_alert("G1", 5)], [], None, set()) == {"alerts": 1}


def test_markdown_states_the_outcome():
    sites = [{**_site("G1", 0.8), "name": "Glacier", "kind": "glacier", "observations": []}]
    alerts = [_alert("G1", 44.6)]
    r = {"aoi": {"name": "Test"}, "period": [EVENT - timedelta(days=60), EVENT + timedelta(days=5)],
         "event_time": EVENT, "event_lonlat": [85.5, 28.3], "scenes": {"S1": 10, "S2": 3, "skipped": 1, "failed": 0},
         "sites": sites, "focus_sites": ["G1"], "alerts": alerts, "change_events": [],
         "summary": summarize(sites, alerts, [], EVENT, {"G1"})}
    md = render_markdown(r)
    assert "Warned before the event:** yes, MEDIUM alert 44.6 h ahead" in md
    assert "Alerts before the event: **1** new, 0 updates, 0 all-clears. After it: **0** new" in md

# Test protocol for held-out slope failures

Committed before any image of a held-out event was analysed by this method. Everything below was chosen on
development data (Lhende and Khumbu, August 2022 – December 2023). Later changes are added at the end with
date and reason; nothing above them is edited.

## Frozen method

| Step | Setting |
|---|---|
| Images | Sentinel-1 RTC (Planetary Computer), VV, every track with enough images |
| Usable stretch | from the latest archive version change of the track (`version_breaks`), earliest August 2022 where nothing earlier is known to be consistent |
| Reference | mean of the last calendar year that ends before the evaluated period; at least 10 images; images of that year are left out of their own reference |
| Motion | stacked correlation curves, 48 px window, 16 px step, 900 m slope units (`himsat/detect/profiles.py`) |
| Scene-wide errors | smooth shift with height, then 3 shared patterns over 730 days (`shared_mode_scores`), at least 12 images per track |
| Watched ground | slope ≥ 20°, above 3300 m (Himalaya), 2000 m (Blatten, Piz Scerscen), 1000 m (Brienz) |
| Statistic | mean of the last 3 passes / own past spread (`short_average`, `own_spread`) |
| Alarm | statistic above the network threshold (`network_thresholds`) for **5 false-alarm passes a year** |

## Audit on quiet years (before the held-out events)

Lhende and Khumbu, 2024 – 2025, reference 2023. Reported: alarm passes per year against budgets 0.5 – 40
with exact Poisson 95 % intervals. The budget *holds* for an area if the interval at budget 5 contains 5 or
lies below it. If it fails, the method is not changed for the held-out test; the failure is reported and
the held-out results are read with the audited rate instead of the nominal one.

## Held-out events

| Event | Failure (UTC) | Point | Evaluated period | Reference |
|---|---|---|---|---|
| Rasuwa / Langtang Lirung, Nepal (primary) | 2026-08-26 02:52 | 28.2890 N 85.5300 E | from 2026-01-01 | 2025 |
| Blatten / Kleines Nesthorn, Switzerland | 2025-05-28 13:24 | 46.3990 N 7.8410 E | from 2025-01-01 | 2024 |
| Piz Scerscen, Switzerland | 2024-04-14 04:56 | 46.3783 N 9.9007 E | from 2024-01-01 | 2023 |
| Brienz/Brinzauls, Switzerland (short history) | 2023-06-15 21:00 | 46.6720 N 9.5990 E | from 2023-01-01 | Aug – Dec 2022 |
| Chamoli / Ronti, India (only if evaluable) | 2021-02-07 04:51 | 30.3750 N 79.7320 E | from 2020-08-01 | 2019 |

Points: Rasuwa from the published seismic and image solutions; Blatten between the swisstopo positions of
Kleines Nesthorn and Birchgletscher; Piz Scerscen the swisstopo summit; Brienz the slope just above the
village; Chamoli the approximate source on Ronti's north face. No published detachment
polygon was used, hence the wide radius below.

An event is *evaluable* if at least one track has 10 reference images inside one archive version and the
network threshold is finite during the last 90 days before failure. Otherwise it is reported as not evaluable.

**Detection**: at least one alarm, on an image acquired before the failure, from a slope unit whose centre
lies within 1.0 km of the point, in the last 90 days. Lead time = failure minus the first such alarm.

**Chance level**: the share of watched positions at least 3 km from the point that have an alarm within
1.0 km in the same 90 days.

**Always reported**: result at budgets 2 and 20 as well; alarms elsewhere in the area; the slip series at
the point on every track; the slip that would have been detectable there (injection at the point one year
before the failure, with the measured response of 0.77 – 0.92).

Each event is run once with these settings. Bug fixes that change a result are listed below with both results.

## What is expected

On development data the method finds 56 % of 4 m slips, 21 % of 2 m slips and 1 % of 1 m slips that build
up over 48 days on a 900 m patch, at 5 false-alarm passes a year. Published claims for Rasuwa before the
failure range from no resolvable motion to at most 0.40 m in 48 days. **A miss at Rasuwa is therefore the
expected result**, and an alarm there would need checking against the chance level before it is believed.
Blatten moved by metres a day in its last week and by decimetres a day before; it is the positive control.

## Prospective test

The same frozen rule runs from 1 January 2027 on the Rasuwa–Lhende area. Alarms are to be logged with the
date they were raised and scored after one year against the budget and against reported slope failures.

## Amendments

**Amendment 1 (31 December 2026, before any score near a held-out source was computed).** The archive
changed on all Rasuwa tracks in May – July 2026 (Sentinel-1D replaced 1A in late June), so the primary test
is *not evaluable* as written, and is reported so. A **secondary** analysis is added for events that are not
evaluable for this reason. It differs from the frozen method in two points only:

- each track is joined across its version changes (`level_breaks`): the first 3 images after a change set
  the new level, are not scored, and the noise of later images is widened for the error of that level;
- images whose match to the reference falls below half of the track's usual match are dropped.

Checked on development data (Lhende, reference 2021, change of July 2022): in the four months after the
change, alarm passes at budget 5 fell from 14 to 3 (1.7 expected). Known limits: slip during the first three
images after a change is lost, which at Rasuwa means late June to late July 2026, and the false-alarm rate
after a change is probably above nominal. A detection counts as secondary evidence only and is reported with
its chance level.

**Bug fix (31 December 2026).** `heldout.py` applied the latest archive change of any track to all tracks,
whereas the protocol defines the usable stretch per track. Before the fix Chamoli came out as not evaluable;
after it, tracks without a change are used. Rasuwa is unaffected (all three tracks changed).

**Amendment 2 (31 December 2026, before any score near the Blatten source was computed).** Blatten is *not
evaluable* as written: all four tracks show a change in early May 2025. Scene-wide statistics show why.
Sentinel-1C joined 1A there, and its images sit 1 – 5 m away from 1A images on steep ground, alternating pass
by pass, while the 1A series itself does not change. The secondary analysis of Amendment 1 therefore levels
**each satellite** to the main one (`join_versions`), instead of assuming one date of change. Results on the
development areas are identical (one satellite only). The Rasuwa secondary analysis is repeated with this
version and both results are kept.

**Bug fix 2 (31 December 2026, found by an independent review after all results were known; written before anything was
recomputed).** The path along which slip was searched was wrong. `slip_sensitivity` assumed that a sliding point leaves a flat
terrain model. In a terrain-corrected image, ground that slides along the slope stays on the terrain and is drawn at its true
horizontal position, so the shift is cos(slope) metres downhill per metre of slip, for every viewing direction. The old path was
up to twice as long on slopes facing away from the radar and too short, or reversed, on slopes facing it. The test of the
estimator used the same wrong path and could not notice. What changes:

- path: `slip_path`; checked against terrain correction solved from first principles (`tests/test_slip.py`);
- mask: slopes in layover or shadow are left out (`radar_visible`) instead of slopes with a "sensitivity" below 0.4;
- the response of the estimator (true against reported slip) is measured again and used in the simulations;
- the chance rate uses a circle of 1 km, as this protocol says, and not a square.

Everything else stays: areas, dates, budget, thresholds, detection rule, events. All curves, audits, events and simulations are
computed again **once**, for both measures, and both results are reported. The old ones are in `results/before_geometry_fix/`. The
events are no longer unseen, so the new results are a correction and not a second chance: an alarm that appears only now
would be reported, but not counted as a success of the rule.

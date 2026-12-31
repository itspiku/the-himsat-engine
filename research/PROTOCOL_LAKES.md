# Protocol 4: new lakes behind blocked rivers, seen by radar

Written on 31 December 2026, before the detector (now `research/new_lakes.py`) was run on any real image.

## Why

After the avalanche of 26 August 2026 two lakes stood in the upper Lhende Khola. An Indian Cartosat-3 image of 28 August shows 0.16 km² at
28°19′59″ N 85°28′59″ E and 0.18 km² at 28°17′36″ N 85°30′38″ E. The lower one overflowed from 28 August on, the upper one on 29 August
([Centre of Hydrology and Water Resources Research, Nepal, assessment report II](https://giwmscdnone.gov.np/media/pdf_upload/1_Situation_Report_Bhotekoshi%20Flood_2026_CHWRR_hnmns6o.pdf)).
HimSat reported neither: its radar step only measures lakes it already knows.

## What was already known, and therefore can bias this

We looked at the ten radar images of Rasuwa from 4 August to 9 September 2026 before designing the detector. The lower lake is dark on 28 August
and gone on 31 August. The upper one lies partly in radar shadow. **Both Rasuwa lakes are design data; finding them proves little.**

## Fixed before the first run

- Terrain: Copernicus DEM at 30 m. Radar: VV, terrain-corrected, averaged to 30 m.
- Possible lakes, their minimum size (45,000 m²), dam heights, surroundings and the score: as in the module at this commit.
- Before: per pixel, the median of the last 2 to 4 passes of the same orbit, at most 60 days old. Fewer than 2: the pass is not tested.
- A report: a detection that does not overlap one of the last 60 days. Detections of all orbits count together.

## Limit

Quiet data for the choice: Khumbu 2022 – 2025, Lhende 2022 – 2024, Blatten 2022 – 2024, Piz Scerscen 2022 – 2023, Brienz 2022, Chamoli 2019 – 2020.
Every report there counts as false. The limit is the smallest of 2.0, 2.5, 3.0 … dB with **at most one report per 1,000 km² and year** over all
these areas together. Nothing else is tuned.

## Amendment 1 (31 December 2026, before any test result was opened)

With the first version the limit came out at 10.5 dB (`results/new_lakes_rule_v1_choice.json`), more than the 8.5 dB by which the lower Rasuwa lake had
darkened. Nobody had looked at the test years or the known lakes at that point; the run of the test years was stopped and their files set aside unread. We looked at the 83 reports above 5 dB in the
years of the *choice* only. Most lie on glaciers above 5,000 m, and 46 of 83 fall into March to May, when wet snow darkens whole valley floors. So:

- No dam on a mapped glacier (OpenStreetMap outlines), and no lake with more than half of its area on one.
- The lake must also stand out from the river below the dam and above the lake (150 m to 1.1 km away). The score is the smallest of the
  three differences. At least one river reach must be visible.
- Dam heights in steps of 25 % from 10 to 117 m, because the reach above the lake is only known if the level is.

The rule for the limit, the tests and the decision stay the same. There will be no second revision: if this version fails, the detector is recorded as failed.

## Tests, once each

1. **Quiet data not used for the choice:** Khumbu 2020 – 2021 and 2026, Lhende 2019 – 2021 and January – 25 August 2026, Blatten 2020 – 2021, Piz Scerscen 2020 – 2021, Brienz
   2020 – 2021, Chamoli 2018. Reports per 1,000 km² and year.
2. **Known lakes elsewhere**, none of which we have looked at in radar images:

| Lake | Blocked | Gone or lowered | Place |
|---|---|---|---|
| Baige, China, first | 10 Oct 2018 | 12 – 13 Oct 2018 | 31.082 N 98.705 E |
| Baige, second | 3 Nov 2018 | 12 – 14 Nov 2018 | same |
| Sedongpu, China, first | 17 Oct 2018 | about 60 h later | 29.748 N 94.938 E |
| Sedongpu, second | 29 Oct 2018 | about 31 Oct 2018 | same |
| Hítardalur, Iceland | 7 Jul 2018 | stayed (0.47 km²) | Hítará river, about 64.8 N 22.0 W |
| Hapuku, New Zealand | 14 Nov 2016 | breached in 2017, a small lake stayed | 42.237 S 173.664 E |
| Rishiganga (Chamoli), India | 7 Feb 2021 | stayed for weeks (about 500 × 100 m) | below 30.47 N 79.73 E, exact place not published |
| Chilcotin, Canada | 30 Jul 2024 | 5 Aug 2024 | about 22 km above the bridge at 51.828 N 122.563 W |
| Blatten, Switzerland | 28 May 2025 | lowered from 30 May on | about 46.41 N 7.82 E |
| Mataian, Taiwan | 19 – 21 Jul 2025 | overtopped 23 Sep 2025 | 23.715 N 121.299 E |

*Added the same day, before any result of the known lakes was seen:* a detection counts for a lake if its dam lies within 3 km of the place in the
table. For Hítardalur, Rishiganga and Chilcotin, whose place is only roughly known, and for Baige, whose lakes were tens of kilometres long, within 10 km.
At the allowed rate, a false report falls into such a circle and period in at most about 5 of 100 cases.

A lake is *found* if a report within the period (for lakes that stayed: within 60 days) overlaps the river reach above the dam. It is *not seen* if no
pass of the period can be tested. For every lake we give the first pass of the period, the first report, and the delay since the blocking.

## Decision

The detector goes into the monitoring if at least half of the lakes with a testable pass are found **and** test 1 gives at most two reports per 1,000 km² and year. Reports always
wait for an officer. If it fails, it is recorded as failed and stays out.

## Amendment 2 (31 December 2026): the first verdict is withdrawn, a scale error

A first verdict ("failed, 0 of 10, limit 9.0 dB") was published on this branch. **It is not valid.** An independent reviewer found that the script read the stored
images of the quiet years at twice their true value in dB (steps of 0.05 dB, read as 0.1). The images of the known lakes were read correctly. So the limit was
chosen on doubled numbers and applied to true ones. Doubling also made ordinary ground look too dark to be tested: at Brienz only 1 % of the possible
lakes were tested instead of 97 %. The first results are kept as `results/*_wrong_scale.json`. The reason for amendment 1 (10.5 dB against 8.5 dB at Rasuwa) rested on the
same error; the glacier and river conditions stay, because a second change now would be made with knowledge of the test.

What we already know, and what follows from it:

- **The scores of the known lakes do not change, and we have seen them.** Best score near each place: Mataian 6.4, Blatten 5.4, Hítardalur 3.7, Hapuku 3.5,
  Chilcotin 3.5, Baige (second) 2.9 dB, the other four below 2 dB. The detector can therefore pass only if the corrected limit is 3.0 dB or lower.
- So nothing is changed except the scale. The limit follows from the quiet years by the same rule, the tests and the decision are the same.
- The reviewer also found that overlapping candidates were sorted out at 2 dB instead of at the limit, unlike in live use, which can hide reports and
  lakes. Everything is therefore computed both ways, and **the detector is adopted only if it passes both ways**.

Differences between this text and the code, left as they were: the reach above the lake runs from 300 m to 1.3 km, and is not compared for lakes longer than
5 km; "70 % of the lake" means 70 % of its testable cells; the test period of Lhende contains the images of 4 to 25 August 2026, which we had seen.

## Result (31 December 2026, correct scale): failed

`results/new_lakes_rule.json`, "registered" and "overlaps_at_the_limit".

| | As registered | Overlaps resolved at the limit | Needed |
|---|---|---|---|
| Limit from the quiet years of the choice | 5.0 dB | 5.5 dB | – |
| Reports in other quiet years, per 1,000 km² and year | 1.36 (7 reports) | 0.97 (5 reports) | at most 2 |
| Known lakes found | **2 of 10** | **1 of 10** | at least 5 |

Mataian was reported 25.4 days after the river was blocked and Blatten, only in the first column, after 6.7 days. Images of the first days existed in both cases.
**The detector stays out of the monitoring.** HimSat still cannot report a new lake by radar.

Why, looked at only after the first verdict and only on the lower Rasuwa lake (design data, 3.9 dB): to the eye the lake is clear on 28 August. The dark area measures 0.11 km² and
is 719 m long, close to the 0.11 km² and 770 m in public reports. In the elevation model, however, the same pixels lie between 2,864 and 3,089 m. No lake surface does that,
so image and terrain do not fit together. The range error of this archive (finding 15 in the log) is about 90 m on this orbit, which is wide compared with
the valley floor. This is a likely cause, not a tested one.

What a next attempt would need: images placed correctly on the terrain (geocoded from ESA's own products), and **new** known lakes for its test,
because these ten have now been seen.

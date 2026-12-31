# Research log

A working record of what was tried, what was found and what comes next. Newest entries go at the bottom.

## Aim

Turn HimSat into a slope-warning system whose false-alarm rate is *set in advance and checked*, and
write it up as a paper. Report whatever the data show, including negative results.

## 31 Dec 2026: starting point

**Compute:** laptop (RTX 4050 6 GB, 16 GB RAM) and Kaggle (30 GPU h/week).
**Data without a login:** Sentinel-1 RTC amplitude (Planetary Computer, tracks 19, 85 and 121, 2022 to
today), Sentinel-2, Copernicus DEM, ERA5, USGS events.
**Not available without a NASA Earthdata login:** any radar *phase* data for August 2026. The public
LiCSAR interferograms over the source stop between July 2024 and February 2025.

### What is already published about Rasuwa 2026

The size of the precursor is disputed. "~10 mm/month", used earlier in this repository, is one press
quote and not an established value.

| Claim | Source | Status |
|---|---|---|
| ~10 mm/month, accelerating | Shirzaei, Nature news Q&A, 2 Sep 2026 | number confirmed only through citing papers |
| up to 40 cm line of sight, 7 Jul – 24 Aug | [ICIMOD synthesis](https://lib.icimod.org/records/cmvpd-v1914) | preliminary; method not described |
| ≤ ~13 mm/month over seven weeks | [Sah, preprint](https://eartharxiv.org/repository/view/14902/) | preprint |
| at most a few cm | [Szabó & Weltsch](https://www.mdpi.com/2072-4292/18/23/4099) | peer-reviewed |
| 0.96 m in 24 days, not above controls (NISAR offsets) | [Meena, preprint](https://egusphere.copernicus.org/preprints/2026/egusphere-2026-5462/egusphere-2026-5462.pdf) | preprint |

### What we must not claim as new

Matched-control detection limits (Sah), negative controls (Ming & Du), injection tests on InSAR
(Szczodrak et al., Khattak et al.), multi-event hindcast with alert burden (Szabó & Weltsch).

### What appears open ("not found in our searches", not "first")

1. Sequential detection with a false-alarm budget for a whole network of slopes.
2. Causal replay using only what was available on each date.
3. A frozen rule tested **prospectively**.
4. Lead-time-resolved injection and recovery for image-based slope motion.

### Weaknesses found in the v1.0 engine

- Every cell is tested on every date at z ≥ 3 with no correction for repeated looks.
- Offsets are projected on the horizontal downslope direction and ignore radar geometry. On slopes that
  face the radar, horizontal and vertical motion nearly cancel, so those slopes are almost blind.
- Each pair compares two speckled images.

## Plan

1. `himsat/detect/slip.py`: geometry-aware slip fitted directly against a multi-year reference. Tune on
   quiet years (2024–2025) only.
2. Sequential detector (e-detector, Shin, Ramdas & Rinaldo) with a network false-alarm budget.
3. Freeze the protocol in git **before** running 2026 or any event.
4. Test on Rasuwa 2026, control areas and other events. Then integrate and write the paper.

## 31 Dec 2026: method

**Measurement** (`himsat/detect/slip.py`, `slip_series.py`). Slip is fitted directly against a mean of
same-season images from the three previous years, using the apparent shift that each radar track would
show for downslope motion. Synthetic checks: bias under 1 % after replacing the two-point image gradient
(it overstated slip by 7 %). Incidence computed from the scene footprint agrees with published angles
within 0.5° on all three tracks (near-edge constant set to 31.2° on these same three tracks).

**First look at real noise** (4 km test area near Langtang Lirung, 2024–2025 only): position scatter over a
900 m unit is 0.50, 0.50 and 0.66 m on tracks 19, 85 and 121 after common-mode removal, about 0.06 pixel.
Lag-1 autocorrelation is about 0.1.

**Alarm** (`himsat/risk/sequential.py`). Conformal rank → bet → Shiryaev–Roberts, averaged over whole
detectors. P(false alarm within n looks) ≤ n/b, so b = K·n/F keeps the expected number of false alarms
per year at or below F for K slopes, without assuming independence *between slopes*. It does assume that
one quiet slope's scores are exchangeable in time. That is approximate, so it has to be audited.

**Data split, fixed before any result was seen**

| Use | Data |
|---|---|
| Development | Lhende/Langtang and Khumbu, up to end of 2023 |
| False-alarm audit | the same areas, 2024–2025 |
| Held out | Rasuwa 2026; Chamoli 2021; Blatten 2025; Piz Scerscen 2024; Brienz 2023 |

`research/common.py` refuses to load held-out data until `research/PROTOCOL.md` exists.
The four small-area noise figures above came from 2024–2025, which is audit data. No design choice was
made from them.

**Compute.** Kaggle works with the project token but has no internet access until the account is
phone-verified, so downloads run locally (`research/areas.sh`, restartable, about 5 MB/s).

### Next steps (as planned on the first day; current ones are at the end)

1. When `data/research/areas.log` shows lhende VV summed: `python research/experiments.py dev lhende`
   (set `PYTHONPATH=".;research"`), choose the design, then `audit`.
2. Write and commit `research/PROTOCOL.md`: design, budget, events, and what counts as a detection.
3. Run the held-out events once. Record the results here whatever they are.
4. Integrate: pipeline stage, database table, API, map layer, alerts.
5. Paper in `paper/`, with references checked against Crossref or the source page.
6. Start the prospective test: frozen rule on live data from 1 January 2027.

### Finding 1: the first slip estimator is noisier than v1.0

`research/exp_noise.py lhende 19`, 55 pairs of 36 days, 2022–2023, 581 slope units of 900 m. Error of a
36-day slip difference, converted to metres of true slip:

| Method | median | quartiles |
|---|---|---|
| v1.0 offset tracking (median of chips, direct pair) | **0.57 m** | 0.36 – 1.38 |
| slip.py (pooled least squares, same-season reference) | 1.09 m | 0.77 – 1.66 |

The new estimator is worse on 76 % of units. The 0.5 m seen earlier came from one small, easy area. Two
open questions: does v1.0 respond fully to very small shifts, and does the extra noise come from the fit
or from comparing with year-old images? `research/exp_estimators.py` answers both by warping real images
by a known slip. (Also from the geometry: 13 % of units are nearly invisible to v1.0 on this track, and
on 6 % it would read downslope motion with the wrong sign.)

### Finding 2: the open RTC archive has geocoding discontinuities that look like slips of 1–10 m

`research/geocoding_versions.py` measures every image of a track against one fixed reference (2025). On
track 19 (Planetary Computer `sentinel-1-rtc`, Langtang), slope positions fall into discrete levels:
median offsets of 1.8, 2.7, 3.8, 5.1 and 5.7 m that hold for months and differ from slope to slope. In
winter 2019/20 they alternate with every switch between Sentinel-1A and 1B. From 31 July 2020 onwards the
track is consistent (0.65 m). Track 85 shows a lasting step in early 2022.

Bedrock does not move like that, so this is a change in how pixels were placed on the terrain (terrain
model or processor); the catalogue metadata do not flag it. Consequences:

- pairs and references must stay within one version, or they report false slips;
- the first evaluation of `slip.py` was unfair to it, because its references mixed versions;
- the 2025 baseline season and the 2026 images used by v1.0 fall inside one version on track 19. *(Corrected later: not
  true after June 2026, see held-out test 1 and finding 13. The published 2026.10-7 hindcast contained false motion.)*

### Finding 3: the nominal alarm budget fails on real slopes without further care

Development years, tracks 19 + 85, first slip estimator: 39 alarm episodes per year against a budget of 1.
Scores on the same track are correlated at 0.71 from one pass to the next, so they are not exchangeable.
Part of this comes from finding 2. To be repeated on version-consistent data.

### Correction to the estimator comparison

The first run of `exp_estimators.py` warped the stable ground too, which cancelled part of the injected
slip (responses 0.35 – 0.6 for every method). Those numbers are discarded and the test was rerun with only
the steep slopes moving.

### Finding 4: removing scene-wide patterns restores the alarm budget (development years, one track)

Geocoding changes and atmosphere move thousands of slopes together; a failing slope moves alone. At each
date, the leading spatial patterns of the past 730 days (that date included, nothing later) are removed
from every slope before scoring. Track 19, evaluated June 2022 – December 2023, budget 5 episodes a year:

| Shared patterns removed | slip scatter | rank autocorrelation, lag 1 | scores above 3 | alarm episodes a year |
|---|---|---|---|---|
| 0 | 1.06 m | 0.76 | 4.1 % | 12.6 |
| 1 | 0.62 m | 0.24 | 0.7 % | 3.2 |
| 2 | 0.55 m | 0.21 | 0.5 % | 0 |
| 3 | 0.51 m | 0.13 | 0.5 % | 0.6 |
| 4 | 0.47 m | 0.17 | 0.5 % | 0 |
| 6 | 0.42 m | 0.25 | 0.3 % | 1.3 |
| 8 | 0.40 m | 0.22 | 0.3 % | 0 |

Three is chosen: lowest autocorrelation, no gain in alarms beyond it. The window includes the July 2022
geocoding step, which the method absorbs. Caveats: 1.6 years of one track cannot distinguish these rates
well; the reference used here is the year 2025, which is not causal, so the runs that count use a
reference year that ends before the evaluated period; and loss of real motion must be measured by
injection. Track 85 has the same archive problem: 4.9 m before 23 July 2020, consistent afterwards.

### Finding 5: version changes are abrupt, datable and visible in the match quality

Against a 2021 reference, median jump across slopes (five images before / after):

| Track | Change | Jump | Match to the reference (`gain`) |
|---|---|---|---|
| 19 | 9 – 21 July 2022 | 3.7 m | 0.98 → 0.66 |
| 85 | 21 Dec 2021 – 2 Jan 2022 | 6.4 m | 0.99 → 0.86 |
| 121 | 6 – 18 Oct 2020 | 7.2 m | (before the reference year) |
| 121 | 16 – 28 July 2022 | 7.7 m | 0.99 → 0.68 |

Consequence: with a reference from before a change, three tracks gave 21 alarm episodes a year against a
budget of 5, and an injected 4 m slip was found in only 15 % of cases. Pattern removal does not rescue a
bad reference. Rule adopted: use only images after the latest version change of a track, reference included.
Development therefore uses August 2022 – December 2023 with a 2023 reference (images of the reference year
are left out of their own reference). The audit stays 2024 – 2025 as fixed in advance.

### Finding 6: which estimator (corrected warp test, 19 pairs, track 19)

Slip-equivalent error of a 36-day difference (quartiles, m): stacked correlation curves 0.47 / **0.69** /
1.01; v1.0 0.49 / 0.79 / 2.08; pooled least squares 0.57 / 0.83 / 1.24 at best. Responses to 1 m of true
slip are 0.74 – 0.94. Least squares does not win. Stacked curves (`research/profile_sums.py`) are the
candidate to beat as a full time series.

### Finding 7: stacked curves + short average + network maximum (development, Lhende, Apr – Dec 2023)

Same three tracks, clean stretch, reference 2023 (not causal, development only), 48-day accelerating slips
injected on 900 m patches by shifting the correlation curves.

- Scatter per pass: stacked curves 0.23 / 0.32 / 0.30 m (tracks 19 / 85 / 121), least squares 0.31 / 0.43 /
  0.39 m. Stacked curves replace least squares.
- At an equal *observed* 5 alarm episodes a year, share of 2 m / 4 m slips found (at least 7 days ahead):
  conformal Shiryaev–Roberts 0.23 (0.05) / 0.64 (0.27); mean of the last 3 passes 0.70 (0.11) / 0.95 (0.81).
  Pre-failure slip is short, so slow accumulation costs more than it brings.
- Calibration for the short average: the largest value over ALL slopes at each pass is ranked against the
  earlier passes' largest values. This controls the number of alarm passes a year for any dependence
  between slopes; it assumes that quiet passes are exchangeable in time. (Maximum-statistic idea from
  brain imaging.) Eight variants were compared; chosen: 3 passes, each slope divided by its own past 90 %
  quantile. Alarm passes a year for budgets 2 / 5 / 10 / 20: 0 / 0 / 1 / 9.
- At budget 5: 1 m 0.05, 2 m 0.58 (0.10 a week ahead), 4 m 0.86 (0.69 a week ahead).
- Weak points: one area, nine months, best of eight variants; the network maximum peaks in June (snow melt);
  the injection assumes a response of 1 while warped images gave 0.83. So real slips look about 15 – 20 %
  smaller than injected ones, and the detection rates above are optimistic by that much in slip.

### Finding 8: matching windows blur small slopes, and smaller ones blur less

Real images warped by a known slip on isolated 900 m patches (track 19): share of the true slip that is
reported, for 1 m / 4 m: 64 px 0.62 / 0.74, **48 px 0.77 / 0.92**, 32 px 0.71 / 0.85. Injections now use the
measured response. Interpolating correlation surfaces also caused errors up to 0.8 m on synthetic ground
(peak locking); the curves are now evaluated from the Fourier series. With both corrections, at budget 5 on
Lhende 2023: 4 m slip found in 56 % of cases (43 % a week ahead), 2 m 21 %, 1 m 1 %.

### Audit (2024 – 2025, frozen design, `research/results/audit_*.json`)

Alarm passes a year (95 % interval):

| Budget | Lhende | Khumbu |
|---|---|---|
| 1 | 3.0 (1.1 – 6.5) | 2.5 (0.8 – 5.8) |
| 2 | 6.5 (3.5 – 11.1) | 3.5 (1.4 – 7.2) |
| **5** | **10.0 (6.1 – 15.4): fails** | **5.0 (2.4 – 9.2): holds** |
| 10 | 18.5 (13.0 – 25.5) | 8.5 (5.0 – 13.6) |
| 20 | 25.5 (19.0 – 33.5) | 18.5 (13.0 – 25.5) |

The budget holds in Khumbu and is exceeded twofold in Lhende. As fixed in the protocol, the method stays as
it is and held-out results are read with the audited rate. The slow comparator exceeds its budget in both
areas (12.0 and 9.5 a year at budget 5), although its nominal guarantee looks stricter. `z >= 3` would have
fired somewhere on 98 % / 93 % of passes.

### Held-out test 1, Rasuwa: NOT EVALUABLE under the frozen protocol

No score near the source has been looked at. The archive changes on all three tracks in the months before
the failure (scene-wide statistics, reference 2025):

| Track | Change | Jump across slopes | Usual | What happened |
|---|---|---|---|---|
| 19 | 18 → 25 June 2026 | 1.6 m | 0.30 m | Sentinel-1D replaces 1A |
| 121 | 25 June → 2 July 2026 | 2.2 m | 0.50 m | Sentinel-1D replaces 1A |
| 85 | 23 April → 5 May 2026 | 9.1 m | 0.55 m | same satellite; match falls from 0.73 to 0.15 |

The protocol wants ten reference images inside the same archive version as the evaluated images. Only
4 – 6 images per track exist between the change of satellite and the failure. Any comparison of images from
before and after late June 2026 in this archive shows metres of apparent slope motion that is not motion.

### Held-out test 1, Rasuwa, secondary analysis (Amendment 1): no detection

Levelled across the 2026 archive changes; three tracks, 24 passes in the last 90 days, 23 slope units within
1 km of the source. No alarm near the source at budgets 2, 5 or 20. Highest level near the source 2.33;
threshold at the end 7.15 (budget 5). Elsewhere in the area: 10 alarm passes in 0.65 years, about three times
the nominal budget of 5 a year, as warned in the amendment. This is the result the protocol expected.

### Held-out test 2, Chamoli 2021 (strict): evaluable on tracks 56 and 129, no detection

15 passes in the last 90 days, 34 slope units within 1 km. No alarm near the source, and none anywhere in
the area in 0.52 years, at any budget. Highest level near the source 2.47, threshold 7.35. (An earlier
version of this note said that the best unit near the source ranked in the top 3 % of slopes. That is what the
best of 34 units reaches by chance, so it meant nothing. See finding 10 for the fair comparison.)

### Finding 9: satellites of the same mission sit metres apart in the archive

At Blatten, Sentinel-1C images jump 1.3 – 5.5 m (spread across slopes) against the 1A images of the same
tracks, alternating pass by pass from April / May 2025, and match the 1A reference worse on three of four
tracks. The 1A series does not change. At Lhende, 1D against 1A: 1.6 and 2.2 m (June 2026). Each satellite is
now levelled to the main one. Mixed-satellite pairs in this archive must not be read as slope motion.

### Held-out test 3, Blatten 2025: strict not evaluable; secondary (Amendment 2) not detected at the set budget

39 passes in the last 90 days, 35 units within 1 km. Budget 5: no alarm; highest level near the source 4.99
against a threshold of 5.56. Budget 20: an alarm 22.8 days ahead, but 25 % of random places have one too, so
it is not evidence. Rasuwa repeated with the per-satellite version: same result as before.

After the fact: units near the source showed 0.3 – 2.9 m of apparent motion in the last 60 days, while 17 m in
three days were reported for the summit. Motion that fast leaves the search range (12 m) and destroys the
match. The first three 1C images of each track were spent on levelling. The positive control failed; the
method was not changed because of it.

### What slip would have been visible at the Rasuwa source (`research/exp_at_source.py`)

True slip injected at 7 positions within 1 km, same images, thresholds and levelling as the secondary test:
0.4, 1 and 2 m are found in 0 of 7 cases whether they build up over 24, 48 or 90 days; 4 m in 5 of 7 (first
alarm 2 days ahead), 8 m in 7 of 7 (2 – 14 days ahead). The missing alarm therefore says nothing about the
published claims of up to 0.40 m: it only excludes metres of slip.

### Held-out test 4, Piz Scerscen 2024 (strict): evaluable on all four tracks, not detected at the set budget

The cleanest test: no archive change on any track, 29 passes in the last 90 days, 31 units within 1 km. Budget
5: no alarm; highest level near the summit 4.58 against 5.42. One alarm pass elsewhere in 0.29 years (1.5
expected). Budget 20: an alarm 2.5 days ahead, but 42 % of random places have one too.

### Finding 10: no source stood out from random places (`research/source_rank.py`, not in the protocol)

The largest score within 1 km of the source over the last 90 days, against places with a similar number of
units. Share of places that scored higher; 50 % is average:

| Event | Highest score in 90 days | Median pass | Last pass |
|---|---|---|---|
| Rasuwa 2026 | 73 % | 87 % | 74 % |
| Chamoli 2021 | 69 % | 35 % | 16 % |
| Blatten 2025 | 12 % | 41 % | 15 % |
| Piz Scerscen 2024 | 26 % | 25 % | 14 % |

None is significant, alone or together (Fisher, first column: p = 0.41). The last-pass column is below 26 %
for three of four, but it was looked at after the fact and is one of several columns, so it is at most a
hypothesis for the prospective test.

### Held-out test 5, Brienz 2023 (strict): evaluable on three tracks, not detected

22 passes, 25 units within 1 km, reference of only 11 – 13 images. Highest level near the slope 3.12 against
4.83. No alarm at budget 20 either. 63 % of random places scored higher over the 90 days. With this, the slip
measure has missed all five events. Track 117 had no images in the reference period.

### Detectable slip at the sources (budget 5, true slip, share of positions found)

| Source | 2 m in 24 d | 4 m in 24 d | 8 m in 24 d |
|---|---|---|---|
| Rasuwa | 0 of 7 | 5 of 7 | 7 of 7 |
| Piz Scerscen | 6 of 8 | 8 of 8 | 8 of 8 |
| Blatten | 4 of 11 | 9 of 11 | 11 of 11 |
| Chamoli | 0 of 10 | 5 of 10 | 10 of 10 |

At Piz Scerscen a uniform slip of 4 m or more over a 900 m patch in the last weeks is therefore unlikely.

### Finding 11: the alerting pipeline paired different satellites

`research/exp_satellite_pairs.py` runs the production speed code on all pairs of 5 – 40 days. Spread of 1 km cell
displacements across the scene: Lhende 0.49 m for pairs of one satellite and 1.53 m for mixed pairs; Blatten
0.76 m and 4.67 m. The error is the same in every mixed pair, so stacking does not average it out. Fixed on 31
December 2026, see 11b.

### Finding 11b: the jumps follow the archive's slices (`research/slices.py`)

**Not our discovery.** Users of the archive reported jumps after platform changes and traced them to slice
boundaries in July – August 2026, and later to how ground range is computed per slice (github.com/microsoft/PlanetaryComputer,
issues 492 and 519). We found them independently from the images, and add: where they fall in our series, how
large the false motion is, and what it does to an alarm rule.

Position of the slice that covers the area centre, from the catalogue only:

| Jump found from the images | Slices on that date |
|---|---|
| Lhende R19, July 2022, 3.7 m | moved 25 km on 21 July 2022 |
| Lhende R121, October 2020, 7.2 m, and July 2022, 7.7 m | moved 150 km on 18 October 2020 and 74 km on 28 July 2022 |
| Lhende R121 2019 – 20, S1A / S1B alternating | 114 km apart, alternating |
| Lhende R85, 5 May 2026, 9.1 m, **same satellite** | moved 17 km that day |
| Lhende R85, December 2021, 6.4 m | **no change: not explained** |
| Lhende R19 / R121, 1A to 1D, 1.6 and 2.2 m | 1 – 2 km: **not explained by slices** |

No slice change on any track of the events that could be tested strictly (Chamoli 56 and 129 after April 2018,
Piz Scerscen, Brienz). False motion of pairs at Blatten grows with the distance between slices (rank correlation
0.73, 73 pairs from four tracks, so not 73 independent values):

| Slices apart | Pairs | Median spread of 1 km cells |
|---|---|---|
| same (one satellite) | 48 | 0.76 m |
| 5 – 30 km | 14 | 2.48 m |
| 30 – 90 km (one track) | 9 | 6.47 m |
| over 90 km (one track) | 2 | 12.15 m |

The alerting pipeline therefore needs the same satellite **and** slices within 5 km (risk model `2026.12-8`). A rule on the
satellite alone, our first fix, would have paired across 5 May 2026.

For Blatten's loss of match (finding 12) this is not the cause: the fall on track 139 shows in 1A images, whose slices did
not move, as well as in 1C images.

### Finding 12 and protocol 2: loss of match (`research/PROTOCOL_MATCH.md`, `research/match_loss.py`)

Idea from inspecting Blatten after the slip measure had missed it, frozen in commit 001922a before it was computed for any
event. Not tuned.

- **Audit 2024 – 2025, budget 5: holds in both areas.** Lhende 5.5 a year (2.7 – 9.8), Khumbu 6.5 (3.5 – 11.1).
- **Hypothesis not supported: 0 of the 3 clean events detected** (at least 2 were required).

| Event | Role | Budget 5 | Highest near source / threshold | Random places higher in 90 days |
|---|---|---|---|---|
| Rasuwa 2026 | test | no | 7.64 / 8.89 | 1.1 % |
| Chamoli 2021 | test | no | 2.19 / 8.17 | 69 % |
| Piz Scerscen 2024 | test | no | 3.51 / 6.89 | 63 % |
| Blatten 2025 | origin of the idea | alarm 7.3 days ahead, chance 0 % | 15.24 / 7.04 | 0 % |
| Brienz 2023 | raw match seen before | no | 3.05 / 4.47 | 74 % |

Blatten: all alarm passes in the area belong to one episode at the source, and it alarms at budget 2 as well (5.8
days ahead). The village had been evacuated about a week earlier on ground observations, so this would not
have been the first warning.

Rasuwa: a near miss that must not be read as a precursor. The high scores come about 86 days ahead and are
gone at the last pass (90 % of places higher). The area had 11 alarm passes in 0.65 years, more than three
times the budget, and early June is when the snow goes.

### Correction to finding 12: the clue was seasonal, the alarm was not

Plotting three years instead of three months (`paper/figures/blatten.pdf`) shows that the match within 600 m of the Blatten source
falls every melt season: to 0.57 in 2023, 0.52 in 2024, 0.47 – 0.51 in May 2025. The drop that suggested protocol 2 was
mostly the season, about two to three weeks early.

The alarm is a different matter. The unit that raised it (0.3 km from the source, 3220 m) went below every earlier
May – July value on three tracks between 21 and 26 May 2025 (R066 0.65 against at least 0.75; R088 0.61 against 0.70; R139 0.48
against 0.61). Highest score near the source from April to mid July: 3.5 in 2023, 4.7 in 2024, 15.2 in 2025. It is a
real surface change of the last week, when large rockfalls from the Kleines Nesthorn onto the glacier were already being watched from
the ground.

### Replay with the corrected pairing: not what we expected (radar only, before the 2025 baseline)

We had expected that measuring speed only between images of one satellite and one slice cut (finding 11) would remove the
two false alarms of July 2026. In a radar-only replay it did the opposite: **0 alerts before the event with the old rule, 2 with
the corrected one** (glacier LHD-G0044 MEDIUM; slope near Lirung Glacier, 85.5375 E 28.2468 N, HIGH, the same place as in
the published hindcast). Neither rule warned near the source.

The old rule was quiet by luck. Its mixed pairs added false uphill motion, which cancelled false downhill motion in the
rest. The comparison was stopped at that point: it also was not a fair one, because the 2025 season was loaded after 2026, and
sites that only become significant with that baseline are not created afterwards. The final replay loads 2025 first.

**Final replay** (31 December 2026, risk model `2026.12-9`, 2025 radar season first, then 1 March to 10 September 2026 with both sensors): the same two
false alarms on 14 July 2026, no warning near the source, and one MEDIUM landslide alert 5.1 days after the event. Nothing was lost (45 radar and 71 optical
images). It ran on two computers, one with slightly older code, and both gave the same alerts. As decided, the filter for position changes was not applied.

*Two corrections to the entries above, found by the statistics review: held-out test 1 (Rasuwa) rests on two tracks and 10 scored passes, not on
three tracks and 24 passes, because all eight passes of track 85 after 5 May 2026 were dropped for bad match. At Blatten only track 88
used its first three Sentinel-1C images for levelling; on the other tracks every 1C image was dropped.*

### Finding 13: one satellite, one slice cut, and still two positions (`research/geocoding_states.py`)

The remaining false motion comes from the Sentinel-1D images themselves. On two of three orbits they sit in at least two
different positions on steep slopes and jump back and forth between them.

| Orbit (10 Jun – 10 Sep 2026) | Spread of cell displacement per pair | Related maps among pairs that share no image (rank correlation above 0.5 or below −0.5) |
|---|---|---|
| 85 | 0.25 – 0.49 m | 0 % of 67 (−0.11 to +0.40) |
| 19 | 0.23 – 0.92 m | 58 % of 52 (−0.83 to +0.80) |
| 121 | 0.32 – 1.58 m | 15 % of 40 (−0.78 to +0.85) |

Two pairs without a common image should not show the same map, and a slope does not move back uphill. LHD-G0044 on orbit
121: +3.9 m from 2 to 14 July, −4.9 m to 26 July, +5.0 m to 7 August, but −0.4 m from 2 to 26 July. Both alerts of 14 July rest on such
pairs from two orbits, so the test "seen on two orbits" confirmed one artefact with another.

What we do about it:

- The limit for "the same slice cut" was too loose. Slices of one cut lie within 0.1 km of each other, different cuts at least
  2 km apart (796 pairs of 99 images), and the limit was 5 km. One pass of 1 May 2025, cut 2.5 km away, had brought 6 – 8 m of false
  spread into the baseline. The limit is now 0.5 km.
- **The two positions are not filtered out yet.** The spread of a pair separates them well in this summer, but snow
  widens it too, and a limit chosen on these images would be tuned to remove these two alerts. It has to be set on other
  areas and years first (next step 1).
- Larger error bars do not help. They are already larger than the observed spread of every pair of this summer; the error is
  systematic, not random.

The cause was unknown to us when this was written; see finding 15. The slope layer removes patterns shared by a whole scene, so it is
less exposed, but it has not been tested against this.

### Finding 15: the cause of the two positions (`research/geolocation.py`, `research/geolocation_check.py`)

**The rule is not ours.** A comment of 24 December 2026 on [issue 519](https://github.com/microsoft/PlanetaryComputer/issues/519) of the
archive (user Parth15-git) proposes it for whole orbits and for changes of slices. We found that it also explains why images of *one* satellite
and *one* slice cut switch between positions, which neither that issue nor [issue 492](https://github.com/microsoft/PlanetaryComputer/issues/492) describes.

ESA stores one table per second that turns slant range into ground range, and prescribes linear interpolation between them. Each
table uses a terrain height averaged from a coarse model. If the satellite passes some 10 m further to the side, one or two
tables can jump. The archive's images behave as if one cubic in time replaced all tables of a slice, so the jump is not undone:

    error = ground range (tables, linear in time) - ground range (cubic through all tables)

It needs only ESA's annotation and never looks at an image. For Sentinel-1D at Rasuwa, median over the area:

| Orbit 121 | 2 → 14 July | 14 → 26 July | 26 July → 7 Aug | 2 → 26 July |
|---|---|---|---|---|
| Change of the error, from annotation alone | −4.0 m | +4.3 m | −5.3 m | +0.3 m |
| "Motion" of glacier LHD-G0044 (finding 13) | +3.9 m | −4.9 m | +5.0 m | −0.4 m |

Orbit 19 switches between −55.5 and −59.5 m. Orbit 85, which showed no false motion, stays between 88.1 and 89.1 m.

**Check in areas that had no part in this** (Blatten in 2023, Piz Scerscen from January to August 2023; pairs of 12, 24 and 36 days):

| Pairs with a change of | Blatten | Piz Scerscen |
|---|---|---|
| 1 m or more: median spread of false motion | 1.08 m (90 pairs) | 0.92 m (54 pairs) |
| less than 1 m | 0.61 m (212 pairs) | 0.74 m (156 pairs) |

On every track, and for each of the three time gaps, pairs with a change have the larger spread. So the *size* is confirmed.

**The *pattern* is not.** Which slopes seem to move, and how far, came out wrong in both areas. We tried two formulas. A plain shift
along the look direction gave a median rank correlation of 0.26 at Blatten, with the wrong sign on three of four tracks. A formula that
also allows for the slope and for the subtraction of flat ground gave −0.01 at Blatten and 0.06 at Piz Scerscen. So the images cannot be corrected with this rule yet; pairs can only be left out.

We have not seen the archive's processing code, so the cause is inferred. The clean solution is to geocode ESA's images ourselves, with linear
interpolation. **Nothing in the alerting pipeline uses this rule.** A limit of 1 m would drop many pairs (about half of the
12-day pairs on some orbits), and it has not been through a test that was fixed in advance.

### Review of the whole project (31 December 2026)

Eight independent AI reviews (code, statistics, paper, documentation, literature, map, clean install, these alerts). Besides
many smaller things they found that a failing SMS gateway could erase an alert, that an old alert could silence later ones for ever,
that alerts could overstate the time to the first place, and that the "radar" detection 26 h after the event was an
optical image. All are fixed and tested (see the changelog).

### Finding 14: the slope layer searched along the wrong path (own error, found by the review)

Slip was searched for, and simulated, along the path of a point that leaves *flat* ground. In terrain-corrected images, ground that
slides along its slope stays on the terrain and is drawn at its true horizontal position. Solved from first principles for a slope of
35° facing away from the radar, a metre of slip moves the image by 0.82 m; our formula said 1.53 m. The estimator's test used the same formula,
so it agreed with itself.

**Every figure in metres of slip in findings 1 to 12 and in the first paper draft is therefore too optimistic, by up to a factor of
two, and all scores have to be computed again.** That is listed as bug fix 2 in the [protocol](../research/PROTOCOL.md), written before the new results.
Old results: `research/results/before_geometry_fix/`. Not affected: the alerting pipeline, and the archive jumps measured with
ordinary offset tracking (findings 9, 11, 13).

**Everything computed again, once.** No event changed its outcome. The limits got clearly worse, and the audit changed which area fails.

| | wrong path | correct path |
|---|---|---|
| Motion, alarm passes a year at a budget of 5: Lhende / Khumbu | 10.0 / 5.0 | 6.0 / 9.5 |
| Loss of match: Lhende / Khumbu | 5.5 / 6.5 | 5.5 / 6.5 |
| Motion, events detected (budget 5; budget 20) | 0 of 5; 2 of 5 | 0 of 5; 0 of 5 |
| Highest motion score near the source against the threshold: Rasuwa | 2.3 / 7.2 | 2.6 / 5.9 |
| Chamoli | 2.5 / 7.4 | 2.9 / 6.3 |
| Piz Scerscen | 4.6 / 5.4 | 3.9 / 5.6 |
| Blatten | 5.0 / 5.6 | 2.9 / 5.4 |
| Brienz | 3.1 / 4.8 | 2.8 / 4.7 |
| Loss of match, Blatten (not a valid test) | alarm 7.3 days ahead | the same, further above the threshold |
| Simulated slip in 24 days, four sources: 2 m found | 10 of 36 | 1 of 36 |
| 4 m found | 27 of 36 | 14 of 36 |
| 8 m found | 36 of 36 | 29 of 36 |
| Share of true slip the estimator reports: 1 m / 4 m | 77 % / 92 % | 72 % / 77 % |

Also new: the intervals of a bootstrap of 60-day blocks (alarms cluster in time) reach from 1 to 12 and from 4 to 15.5 alarm passes a year for motion, so two
years of data cannot tell the budget from twice the budget. Loss of match at Rasuwa crossed the threshold on 13 and 18 April 2026, 134 and 129 days before
the failure: outside the window of the protocol, as did 12 % of distant places in 2026.

**The archive's jumps (findings 2, 5 and 11b), measured again** (`research/archive_jumps.py`). The metre values given there (3.7 to 9.1 m) are not
displacements. At the biggest "jumps" the match falls to 0.04 – 0.11, and the position of such a peak is noise (its spread inside our ±12 m is 7 – 9 m).
What is real is the break in the match, between images of one satellite:

| Track | First image after | Match before → after | Spread of position after | Slices on that day |
|---|---|---|---|---|
| 121 | 18 Oct 2020 | 0.08 → 0.82 | 0.4 m (before: noise) | moved 150 km |
| 85 | 2 Jan 2022 | 0.77 → 0.60 | 5.4 m | no change: unexplained |
| 19 | 21 Jul 2022 | 0.78 → 0.55 | 6.2 m | moved 25 km |
| 121 | 28 Jul 2022 | 0.80 → 0.04 | noise | moved 74 km |
| 85 | 5 May 2026 | 0.73 → 0.11 | noise | moved 17 km |

False motion in metres is known from ordinary offset tracking, which searches much further (finding 11b, up to 12 m).

**Loss of match, simulated at the sources** (`at_source_*_match.json`, not done before): a change of half the surface within 24 days is found
in 0 of 7 cases at Rasuwa, 7 of 10 at Chamoli, 7 of 8 at Piz Scerscen, 11 of 11 at Blatten and 8 of 8 at Brienz. Rasuwa could hardly test this
measure. Both measures together give 10.0 (Lhende) and 12.0 (Khumbu) alarm passes a year instead of the 5 allowed for each.

**What went wrong in the method of work:** the estimator was tested with images warped along the same wrong path. A test must not share a
formula with what it tests. The new test solves terrain correction from range and flight position.

### What the review found missing in this log and in the first paper draft

- **Rasuwa was mostly not observed.** Of the 24 passes in the last 90 days only 10 could be scored: none on track 85, and none on
  any track between 25 June and 30 July. At Blatten it was 28 of 39. The other three events were scored at every pass.
- Loss of match at Rasuwa *does* alarm when 20 alarm passes a year are allowed: 86 days ahead, as do 11 % of distant places.
- The simulations at the sources were placed in the last weeks before each failure, not one year before as the protocol says.
  Brienz was never simulated.
- Slow slip is harder to see than the 24-day figures suggest: 4 m over 90 days is found in 1 of 10 cases at Chamoli, 5 of 7 at Rasuwa, 7 of 11 at
  Blatten and 7 of 8 at Piz Scerscen.
- The rule removes each slope's own steady trend, so constant creep is invisible to it by design.
- Two failures are known to have moved by metres a day (Blatten, the positive control, and Brienz), and both were missed. The simulated
  limits are therefore best cases.

## Next steps (current)

Direction since 31 December 2026: HimSat ranks sites and reports what changed after an event. It does not predict failures.
No more tuning of the 24-day motion rule, no new alert channels, no automatic public alerts.

1. **New lakes behind blocked rivers, by radar: failed.** [Protocol 4](../research/PROTOCOL_LAKES.md) found 2 of 10 known lakes, so the detector stays out of the
   monitoring. A first verdict, 0 of 10, was withdrawn: a script read the quiet years at the wrong scale (found by an independent review). A next attempt needs
   images placed correctly on the terrain (finding 15) and new known lakes for its test.
2. **The filter for position changes:** [protocol 3](../research/PROTOCOL_POSITIONS.md) passed narrowly (70.5 % of the artificial pairs rejected, 70 % needed). It is not in use, because work on motion between
   image pairs has stopped; building it in would need another replay.
3. **Benchmark:** [known events flagged, days of delay, false reports](BENCHMARK.md). To be extended with every new event.
4. **Prospective test** of the slope layer. Set `HIMSAT_SLOPES_ENABLED=true` and run `himsat slopes update rasuwa-lhende` once. From then on
   every pass is appended to `slopes/passes.jsonl`, with its alarms or without any. Do not change the rule. Score it after
   one year: alarm passes against the budget of 5, and alarms against reported slope failures.
5. Radar interferometry over months. It needs a free NASA Earthdata login, which only the owner can create.
6. A person has to check the paper and add authors before it is submitted anywhere.

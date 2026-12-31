# Predicting the 26 August 2026 Rasuwa disaster — execution plan

**Goal:** turn HimSat from a system that *detects* hazards into one that could have *predicted* the
26 August 2026 Lhende Khola rock-ice avalanche and debris flood, and prove it honestly.

> **Archived plan, written 9 November 2026. Not a result.** HimSat gave no warning before the event. InSAR has still not
> been run on real data, no forecast module exists, and whether the slope showed a measurable precursor is disputed.
> Current results: [RESEARCH_LOG.md](RESEARCH_LOG.md).

Created 2026-11-09 · Hackathon: NASA Space Apps, 14–15 November 2026

---

## 1. Where we start from

| Fact | Detail |
|---|---|
| Event | 26 Aug 2026, 02:52 UTC (08:37 NPT). Source 28.2881 N, 85.5282 E, at glacier `LHD-G0049` (5,181 m) |
| Downstream | Resuo and the Rasuwagadhi border crossing are reached in about 15 min; Shyaphru Bensi in about 25 min |
| Current result | **No warning before the event.** Offset tracking (detection limit 2–5 cm/day) saw nothing beyond normal summer motion. Report: `data/hindcasts/rasuwa-2026/report.md` |
| Why | Offset tracking could not resolve the motion. *(Corrected 31 Dec 2026: "about 10 mm/month" was one press quote. Published estimates run from no signal to 40 cm in seven weeks; see [RESEARCH_LOG.md](RESEARCH_LOG.md).)* |
| Already built | InSAR via NASA ASF HyP3 (`himsat/ingest/insar.py`, `himsat insar pairs/run`), the same-season baseline and noise-floor significance tests, hindcast replay, the alert pipeline and the map |
| Never done | InSAR has never been run on real data, because there was no NASA Earthdata login |
| Local state | `.venv`, `data/himsat.db`, the raster cache and the products are gone. The code and the committed reports are intact on GitHub |

## 2. How prediction will work

```
 Sentinel-1 (and NISAR if available)
        │  interferograms (ASF HyP3, NASA)
        ▼
 1. MEASURE    mm-scale displacement time series of the source slope (InSAR, SBAS)
        ▼
 2. DETECT     is it moving faster than the same season last year? (HimSat significance test)
        ▼
 3. FORECAST   inverse-velocity method → estimated failure window (days, with uncertainty)
        ▼
 4. TRIGGERS   rain (NASA GPM IMERG) · heat and melt (NASA MERRA-2 / MODIS) · earthquakes (USGS)
        ▼
 5. WARN       "Slope accelerating: possible failure within X–Y days" → Nepali/English alerts, map
```

**The inverse-velocity method (Fukuzono 1985; Voight 1988)** is the standard tool for forecasting
landslide failure times. A slope that accelerates towards failure has a velocity *v* whose inverse
1/*v* falls roughly in a straight line. Extend that line to 1/*v* = 0 and you get an estimated
failure time. The forecast is re-made after every new satellite pass, using **only data available
on that day**.

## 3. Rules for honest work (non-negotiable)

1. **No peeking.** Every forecast uses only data that existed at that moment, including processing
   delays: Sentinel-1 delivery (~1 day) and HyP3 processing (hours).
2. **Freeze before testing.** Settle thresholds on Rasuwa, freeze `model_version`, and only then run
   the control periods and the other events. Never retune afterwards to make them pass.
3. **Count false alarms.** Every quiet slope and quiet year that triggers a warning is reported.
4. **Report what we find**, including "the data show no usable signal". This is already the
   project's standard (see the README validation section).

## 4. Phases

### Phase 0 — Setup and checks (9–10 Nov)

| # | Task | Owner | Done when |
|---|---|---|---|
| 0.1 | Read the Space Apps Participant Terms: is work started before the event allowed? Record the answer in §8 | You | The decision is written down |
| 0.2 | Read the "Be an Earth System Trend Detective" challenge page: required data and deliverables | You | Notes in §8 |
| 0.3 | Create a free NASA Earthdata account (urs.earthdata.nasa.gov) and authorise the ASF data-access applications | You | Login works |
| 0.4 | Put `HIMSAT_EARTHDATA_USERNAME`, `HIMSAT_EARTHDATA_PASSWORD` and `HIMSAT_INSAR_ENABLED=true` in `.env` (never in git) | You | `.env` is filled in |
| 0.5 | Rebuild the environment: `python -m venv .venv` and `pip install -e ".[dev,insar]"`; run the tests | Claude | All tests pass |
| 0.6 | Check the HyP3 credit balance (`HyP3().check_credits()`) and the cost per job; budget the job count | Claude | Budget in §8 |
| 0.7 | **Find the published source** of the "~10 mm/month precursor" (paper or report: who, which data, which dates). This is our ground truth | Claude + You | Citation in §8 |
| 0.8 | Check NISAR (L-band) data availability over Lhende for Mar–Aug 2026 via ASF search | Claude | Yes/no in §8 |

### Phase 1 — Measure: InSAR time series of the source slope

| # | Task | Details |
|---|---|---|
| 1.1 | List Sentinel-1 SLC scenes | `himsat insar pairs rasuwa-lhende --start 2025-03-01 --end 2026-09-10`. Use every track that covers the source: tracks 19 and 121 (morning, descending) and 85 (evening, ascending) |
| 1.2 | Build the pair network | 12-day consecutive pairs plus 24-day pairs for redundancy, March 2025 to September 2026. 2025 gives the same-season baseline |
| 1.3 | Submit HyP3 jobs | `himsat insar run …`, or burst-based jobs (`INSAR_ISCE_BURST`, cheaper and focused on the source) if available. Watch the credits |
| 1.4 | Time-series inversion (SBAS) | Use **MintPy** (open source; reads HyP3 products) to turn the pair network into a displacement history |
| 1.5 | Correct the atmosphere | In the Himalaya, the atmosphere's effect on radar changes with height and can look like motion. Remove the elevation-correlated phase, and use GACOS or ERA5 if needed |
| 1.6 | Reference and project | Reference to stable rock nearby. Convert line-of-sight motion to downslope motion using the DEM's slope and aspect (as `detect/velocity.py` already does) |
| 1.7 | Coherence map | Record where the measurement is trustworthy. Snow and ice at 5,000 m lose coherence, so separate rock walls from the glacier surface |

**Output:** downslope displacement (mm) against date for the source area and for control areas,
with error bars.

### Phase 2 — Detect and forecast: the key experiment

| # | Task | Details |
|---|---|---|
| 2.1 | Plot the movement | Source vs stable ground vs a control slope, March–August 2026 overlaid on 2025 |
| 2.2 | Significance | Apply HimSat's existing test (`detect/cells.speedup_test`: same-season baseline plus measured noise floor). **When did the speed-up first become significant?** |
| 2.3 | Inverse velocity | New module `himsat/risk/forecast.py`: smooth the velocity, fit 1/*v* against time over the accelerating window, extrapolate to zero, and estimate uncertainty (bootstrap over pairs) |
| 2.4 | Forecast replay | Re-run the forecast as of each acquisition date using only past data. Record the predicted failure window and how it narrows as 26 August approaches |
| 2.5 | Answer the question | "How many days before 26 Aug would a forecast have been usable, and how wrong was the date?" Write it down even if the answer is "none" |

### Phase 3 — Triggers (NASA data)

| # | Data | Use |
|---|---|---|
| 3.1 | **GPM IMERG** rainfall (NASA, 0.1°, half-hourly) | 3, 7 and 30-day rain totals at the source, compared with 2025 |
| 3.2 | **MERRA-2** air temperature (NASA) or **MODIS** land-surface temperature | Positive degree-days: how much heat and melt reached the slope |
| 3.3 | **MODIS** snow cover (MOD10A1) | Snow loss on the source area |
| 3.4 | USGS earthquake catalogue | M ≥ 4 within 100 km |
| 3.5 | Combine | A creeping slope plus a strong trigger raises the alert level. Keep the rules simple and explainable, in `config/risk.yaml` |

### Phase 4 — Build it into HimSat

| # | Task |
|---|---|
| 4.1 | New risk indicators: `insar_acceleration` (significant), `failure_window_days` (inverse-velocity forecast), `rain_7d_percentile`, `melt_pdd_7d`. Bump `model_version` |
| 4.2 | New bilingual alert wording, with the validator extended to check the forecast numbers: "Slope accelerating — possible failure within X–Y days" |
| 4.3 | Map: displacement chart, inverse-velocity chart with the forecast window, rainfall bars, and a **"forecast replay"** slider in the hindcast view showing what HimSat would have said on each day |
| 4.4 | Ingest the InSAR products into the normal pipeline (`ingest_product` already exists), so live monitoring uses them |
| 4.5 | Tests for `forecast.py`: a synthetic accelerating slope gives the right failure time, and a steady slope gives no forecast |

### Phase 5 — Prove it is not luck

| # | Test | Why |
|---|---|---|
| 5.1 | **Rasuwa 2026** with the frozen model | Primary result: lead time and forecast error |
| 5.2 | **Rasuwa 2025** season (no collapse) | False alarms in a quiet year |
| 5.3 | **Other slopes** in the same area that did not fail | False alarms per slope per year |
| 5.4 | **Other events** (verify dates, locations and published studies first): e.g. Chamoli, India, 7 Feb 2021 rock-ice avalanche | Does the method generalise? |
| 5.5 | Results table in the README | Lead time, forecast error (days), hit rate, false alarms. Shown honestly, as in the current validation section |

### Phase 6 — Hackathon delivery (14–15 Nov)

| # | Task |
|---|---|
| 6.1 | Frame the project for "Be an Earth System Trend Detective": *"Was this slope's speed-up a real, significant change, and when did it start?"* |
| 6.2 | Public demo link (hosted API and map) that judges can open without installing anything |
| 6.3 | Story: the disaster → the false "warning" that was only summer → whatever InSAR shows, including nothing → the forecast replay → what Rasuwa would have received |
| 6.4 | Demo video, slides and project page. **Reserve the last 6–8 hours for these** |
| 6.5 | Disclose clearly what existed before the event and what was built during it (per 0.1) |
| 6.6 | Tag a release (`v1.2.0`) with the changelog |

## 5. Timeline

| Date | Work |
|---|---|
| Mon 9 Nov | Phase 0: this plan, rules check, Earthdata account, environment rebuild |
| Tue 10 Nov | Phase 0 finished; ground-truth citation found; HyP3 budget set; first jobs submitted |
| Wed 11 – Thu 12 Nov | Phase 1: InSAR processing and time series (HyP3 runs in the cloud; check it each day) |
| Fri 13 Nov | Phase 2: first look at the precursor and a draft forecast. Go/no-go decision (§7) |
| Sat 14 – Sun 15 Nov | Hackathon: Phases 3–4 (triggers, map, alerts), Phase 5.1–5.2, Phase 6 delivery |
| After the event | Phase 5.3–5.5, other events, write-up |

> If the rules (0.1) say only work done during the event counts, then 9–13 Nov is limited to
> setup, data access checks and learning. Processing and code move into 14–15 Nov, and
> the scope shrinks to Phases 1–2 plus a minimal map view.

## 6. Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Snow and ice destroy InSAR coherence at 5,000 m | **High** | Short (6–12 day) pairs; focus on rock walls next to the source; coherence-weighted averaging; NISAR L-band if available |
| Atmospheric delay mimics motion | High | Elevation-correlated correction, GACOS/ERA5, check against stable reference areas |
| No clear precursor in the data | Medium | Report it honestly. The project still shows how to look, and the trigger layer still adds value |
| HyP3 credits or queue too slow | Medium | Burst jobs; limit to the needed tracks and dates; submit early (10 Nov) |
| The "10 mm/month" claim cannot be sourced | Medium | Treat it as unverified; our own InSAR result becomes the evidence |
| Overfitting to one event | Medium | Section 3 rules; frozen model; control periods and other events |
| Hackathon rules exclude prior work | Unknown | 0.1 decides; fall back to the reduced scope in §5 |

## 7. Go/no-go on Friday 13 Nov

- **Go (full story):** the source slope shows a significant speed-up before 26 Aug, and the
  forecast replay gives a usable window.
- **Go (honest story):** there is coherent data but no clear precursor. Present the method,
  the triggers and the honest negative result.
- **Pivot:** no usable InSAR data (no coherence or no credits). Present the trigger layer plus
  the significance story from the existing hindcast.

## 8. Decisions and findings log

Fill this in as we go.

| Date | Item | Result |
|---|---|---|
| | 0.1 Prior work allowed? | |
| | 0.2 Challenge requirements | |
| | 0.6 HyP3 credit budget | |
| | 0.7 Source of the precursor claim | |
| | 0.8 NISAR availability | |
| | 2.5 Lead time found | |

## 9. Who does what

- **You:** the rules check, the Earthdata account and `.env`, the team and registration, final
  review of the story, and presenting.
- **Claude:** environment, InSAR processing, analysis, forecast module, triggers, map and alerts,
  tests, docs, commits (as `itspiku`).

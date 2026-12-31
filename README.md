# HimSat Engine

**Open-source satellite monitoring of Himalayan glaciers, glacial lakes and steep slopes: which places deserve a closer look, and what changed after a collapse.**

HimSat monitors mapped glaciers (≥ 0.5 km²), glacial lakes (≥ 0.005 km²) and steep high slopes in a catchment. It uses free
Copernicus **Sentinel-1 radar**, which sees through monsoon cloud, and **Sentinel-2 optical**
imagery. It maps lakes, measures how fast ice and rock move, detects fresh avalanche and landslide
scars, traces the downstream flood path to every settlement and hydropower plant, and drafts
bilingual **Nepali/English** alerts with arrival-time estimates. After an officer has approved one, it goes
out by SMS, e-mail, signed webhooks and the **CAP 1.2** standard feed.

**What it is for:** ranking hundreds of sites by hazard and by who lives below them, and showing changes in the
days after an event. **What it is not:** a prediction of when a slope will fail, or a replacement for sensors
and sirens in the valley. Radar passes are days apart, and floods from a collapse arrive within hours.

It was built in response to the 26 August 2026 Lhende Khola rock-ice avalanche and debris flood
(Rasuwa–Trishuli corridor). HimSat makes *looking* at the upstream ice automatic, cheap and transboundary.

> **Status:** v1.0, a research system. **Replayed on the archive, it gave no warning before the 26 August 2026
> event, and it has not yet predicted any real slope failure.** Do not use it as the only basis for a decision
> about safety. See [Validation & limitations](#validation--limitations).

---

## What it does

| Stage | How | Module |
|---|---|---|
| Ingest | Planetary Computer STAC (S2 L2A, S1 RTC, Copernicus DEM), windowed COG reads on a UTM tile grid with disk cache, parallel I/O | `himsat/ingest` |
| Map lakes, ice, debris | **Prithvi-EO-2.0** (NASA/IBM) fine-tuned on weak labels → **SAM** outline refinement → physics rules as guaranteed fallback | `himsat/ml`, `himsat/detect/segmentation.py` |
| Lake area under cloud | Sentinel-1 dark-water mapping (local Otsu) around known lakes | `detect/lakes.py` |
| Ice / rock motion | Sentinel-1 offset tracking (batched FFT cross-correlation, sub-pixel), downslope projection, stable-terrain correction, 12/24/36-day pairs on 3 orbits, only between images of the same satellite and archive slice | `detect/velocity.py` |
| Watch every slope | ~1 km² **watch cells** over all steep, high terrain; inverse-variance stacking, z-score + cross-orbit anomaly test → new "unstable slope" sites | `detect/cells.py` |
| Slope layer (experimental, off by default) | motion and surface change of 900 m slope units against a reference year, with a false-alarm budget for the whole area; map only, never an alert | `pipeline/slip.py` |
| mm-scale creep (optional) | **InSAR** via ASF HyP3 on-demand interferograms; stable-terrain-referenced line-of-sight velocities with the same significance-gated anomaly test | `ingest/insar.py` |
| Scars, cracks, turbidity | S1 log-ratio change (disturbed-scene gate + cross-orbit confirmation), S2 ridge-filter fractures, red/green turbidity, NDVI loss | `detect/change.py` |
| Downstream exposure | D8 flow path with pit escape over GLO-30, height-above-channel corridor test, arrival times per hazard type, OSM + curated assets | `risk/exposure.py` |
| Risk | Explainable hazard (noisy-OR of indicators, size-gated) × exposure; alerts need *observed change* | `risk/`, `config/risk.yaml` |
| Alerts | Facts → self-hosted LLM draft (optional) → strict validator → Nepali/English templates; review queue; Sparrow SMS / Twilio / SMTP / webhooks; CAP 1.2 + Atom | `alerts/` |
| Public map | MapLibre, Nepali/English, live risk, alert feed, site evidence charts, flow paths, hindcast replay, admin review console | `web/` |
| Hindcast | The live pipeline replayed over the archive into a scratch DB → report + replay | `pipeline/hindcast.py` |

```
 Sentinel-1/2 + DEM ─► tiles ─► segmentation · velocity · watch cells · change ─► sites & observations
        OSM assets ─► flow paths & exposure ──────────────────────────────────────┐        │
                                                                                   ▼        ▼
                                               risk (hazard × exposure, reasons) ─► alert policy
                                                                                   │
                   LLM draft ─► validator ─► template fallback ─► review/auto ─► SMS · e-mail · webhook · CAP
```

See [docs/PLAN.md](docs/PLAN.md) for the design decisions and [docs/OPERATIONS.md](docs/OPERATIONS.md) for the runbook.

---

## Quick start (development)

```bash
python -m venv .venv && . .venv/bin/activate      # Windows: python -m venv .venv, then .venv\Scripts\activate
pip install -e ".[dev]"                            # add ,slopes for the slope layer or ,ml for Prithvi/SAM (both need PyTorch)
himsat db upgrade
himsat aoi init rasuwa-lhende                      # assets + glacier inventory
himsat run rasuwa-lhende --start 2026-09-01 --end 2026-09-15 --no-dispatch   # downloads about two weeks of images
(cd web && npm install && npm run build)           # builds the map (needs Node.js)
himsat serve                                       # API + map on http://localhost:8000
```

Web map development: `cd web && npm install && npm run dev` (proxies `/api` to :8000).

### Hindcast the 26 August 2026 event

```bash
python scripts/extend_hindcast_baseline.py rasuwa-lhende my-check 2025-05-01 2025-10-05   # last year's season first
himsat hindcast rasuwa-lhende --start 2026-03-01 --end 2026-09-10 \
  --event-time 2026-08-26T02:52:00+00:00 --event-lon 85.5282 --event-lat 28.2881 --name my-check
```

Do not leave out the first step: without it, speeds are compared with spring, and ordinary summer motion can look like a
warning. Both steps download many images and take several hours. The report is written to
`data/hindcasts/my-check/report.md`. Open the map's **Hindcast** tab to replay it.

### Production

```bash
cp .env.example .env && $EDITOR .env
docker compose up -d                              # PostgreSQL + API/map + monitoring worker
docker compose --profile llm up -d ollama         # optional self-hosted LLM
cp config/subscribers.example.yaml config/subscribers.yaml                  # then replace every contact
docker compose cp config/subscribers.yaml api:/app/config/
docker compose exec api himsat subscribers import config/subscribers.yaml
```

`config/` is copied into the image, so rebuild it after changing `aois.yaml` or `risk.yaml`.

Without Docker, see `deploy/systemd/` and `deploy/nginx.conf`. Operations, housekeeping
(`himsat admin prune`), health/freshness monitoring and InSAR setup are in
[docs/OPERATIONS.md](docs/OPERATIONS.md). Security hardening is in [SECURITY.md](SECURITY.md).

---

## AI components

| Component | Model | Role | Without it |
|---|---|---|---|
| Segmentation | Prithvi-EO-2.0-100M-TL + light decoder, fine-tuned (`himsat ml build-dataset`, `himsat ml train`): agreement score (mIoU) 0.70 with automatic labels, not with ground truth. The trained file is not in this repository | water, snow/ice, **debris-covered ice** (invisible to spectral rules) | physics rules |
| Outline refinement | SAM (ViT-B) with box prompts, accepted only if IoU ≥ 0.6 with the coarse mask | sharper lake areas | coarse outlines |
| Anomaly detection | statistical (watch cells, InSAR series, z-scores, cross-orbit confirmation) | what is unusual for *this* slope | – |
| Risk model | explainable evidence combination | why a site is red | – |
| Alert wording | any open-weight LLM behind an OpenAI-compatible API (Ollama, vLLM, LM Studio, `himsat llm-serve`) | natural English text | validated templates |

**Lake-area benchmark** against published areas of Gosainkunda, Tsho Rolpa, Imja Tsho and Thulagi
(`himsat ml benchmark`): mean absolute error **rules 12.6 % · Prithvi 10.6 % · rules + SAM 8.6 % ·
Prithvi + SAM 10.3 %**. Prithvi is better on dark or turbid lakes but overestimates large ones.
Details are in the [model card](docs/MODEL_CARD.md). The recommended lake-area setting is rules + SAM
(`HIMSAT_SEGMENTER=spectral`, `HIMSAT_SAM_MODEL=facebook/sam-vit-base`).

**LLM safety.** The LLM only sees a fact sheet. Its output is rejected if it contains any number
not in the facts, an unknown URL, a missing site, place, arrival time, risk level or emergency
number, or text in the wrong script. A rejected draft gets one repair attempt, then the
deterministic template is used. Tested with Qwen3-8B (Q4): its first drafts omitted the arrival
time, and given empty facts it invented "within 24 hours", a false emergency number and a fake
URL. The validator caught all of these. Its Nepali was grammatically wrong in ways no automatic
check can catch, so **Nepali text comes from fixed templates by default** (not yet checked by a native speaker)
(`HIMSAT_LLM_LANGUAGES=en`). Enable LLM Nepali only after native-speaker evaluation of your model.

---

## Validation & limitations

### Hindcast of the 26 August 2026 Lhende Khola event

The unchanged live pipeline was replayed over 1 Mar – 10 Sep 2026: 45 Sentinel-1 and 71 Sentinel-2
acquisitions, plus 38 Sentinel-1 acquisitions from May–Oct 2025 for the same-season baseline. Full
report: [data/hindcasts/rasuwa-2026/report.md](data/hindcasts/rasuwa-2026/report.md). The map's
**Hindcast** tab replays it.

| Question | Result (risk model `2026.12-9`, replayed on 31 December 2026) |
|---|---|
| Warning before the event? | **No.** No MEDIUM/HIGH alert within 2 km of the source in the 30 days before. The highest pre-event status there was LOW. |
| False alarms | **2** pre-event alerts elsewhere in six months (1 HIGH near Lirung Glacier, 1 MEDIUM on glacier LHD-G0044, both from the image of 14 July). Both come from images that the radar archive draws a few metres out of place ([finding 15](docs/RESEARCH_LOG.md)). None in the quiet 2025 season (May–Oct). |
| Detection after the event | First confident change within 5 km of the source: optical image taken **26 h** after the event (one small patch, 0.08 km²), radar image taken **58 h** after it (9 patches, 2.8 km²). Such patches are common in the monsoon: 14 of the 41 earlier radar passes had at least one, up to 1.4 km² in a pass, so one patch alone proves little. The first alert (MEDIUM, a landslide 1 km from the lower of two new barrier lakes) came **5.1 days** after the event. HimSat did not see the lakes themselves. |
| Who would have been told? | Nobody without an officer: by default every alert waits for review. |

What the replay taught us. Each row is a model version that we built, measured and revised:

| Velocity baseline | Warning near source | Pre-event alerts elsewhere |
|---|---|---|
| Spring (30–150 days earlier) | MEDIUM, 44.6 h ahead (G0049) | 16 (4 HIGH) |
| Same season 2025 | none | 15 (4 HIGH) |
| Same season 2025 + measured noise floor | none | 2 (1 HIGH) |
| The same, speed only between images of one satellite and slice, one image counts once (current) | none | 2 (1 HIGH), other places |

The apparent 44.6-hour warning was **not a precursor**. G0049 moved at ≈ 0.05 m/day in
August 2026, the same as in August 2025. Against a spring baseline, that ordinary summer speed-up
looked like acceleration, so the "warning" would have been raised every summer. Most of the other
false alarms came from per-pair error estimates that understate the real scatter of offset tracking
(snow, decorrelation, orbit effects). The current model uses each site's own measured repeatability
as its noise floor.

**Conclusion:** Sentinel-1 offset tracking (alarms need at least 5 cm/day over ~1 km²) did not see a
precursor to this collapse. Whether there was one to see is disputed: published estimates range from no
site-specific signal, through ~10 mm/month, to 40 cm in seven weeks
([sources](docs/RESEARCH_LOG.md)). For events like this one, HimSat would need more sensitive
data (the optional **InSAR step** needs a NASA Earthdata login). Today it can map changes in the days after an event,
which is not fast enough to warn people downstream. Offset tracking may help with glacier surges and other fast,
lasting motion.

### Can free radar images warn before a slope fails?

We wrote the rules down first and then tested them on five real failures: Rasuwa 2026, Chamoli 2021,
Blatten 2025, Piz Scerscen 2024 and Brienz 2023. **The motion rule missed all five.** A second measure, surface
change, missed the three events left to test it, and at Rasuwa it could hardly have seen anything. It did alarm 7 days before Blatten, but that case suggested
the idea, and the village had already been evacuated.

* Simulated slides at the five sources show why: 2 m of slip in 24 days was found in 2 of 44 cases, 4 m in 17 and 8 m
  in 37. **A quiet slope on the map is not a safe slope.** (Corrected on 31 December 2026 after an error in the radar
  geometry, [finding 14](docs/RESEARCH_LOG.md). The first figures were too optimistic; no event changed its outcome.)
* At Rasuwa only 10 of the last 24 radar passes could be scored, because the archive changed two months before.
* The radar archive itself creates false motion of metres between images from different satellites or differently cut
  orbit slices. HimSat no longer measures speed between such images. It also places some images of one satellite in two
  different positions, which still causes false alarms ([finding 13](docs/RESEARCH_LOG.md)).

Paper draft (not peer reviewed): [paper/paper.pdf](paper/paper.pdf). Protocols: [research/](research/). All
results, including the failed ideas: [docs/RESEARCH_LOG.md](docs/RESEARCH_LOG.md). In one page: [docs/BENCHMARK.md](docs/BENCHMARK.md).

### Limitations

* Offset tracking raises a speed alarm only for motion of at least 5 cm/day over ~1 km², at least twice the
  baseline, seen on two orbits. Slower precursors need the optional InSAR
  step (`HIMSAT_INSAR_ENABLED`, free NASA Earthdata login). That step is implemented and unit-tested,
  but it hasn't been run against live HyP3 jobs in this repository because it needs credentials.
* **New lakes behind a blocked river are found in clear optical images only.** After 26 August 2026 two barrier lakes stood in the
  upper Lhende Khola, and HimSat reported neither. A radar detector for new lakes failed its test (2 of 10 known lakes,
  [protocol 4](research/PROTOCOL_LAKES.md)) and is not in use.
* Optical evidence (cracks, turbidity, lake outlines) is unavailable under monsoon cloud. Radar
  carries the monitoring then.
* Arrival times assume a constant flood-front speed per hazard type, so they are indicative only.
  They are not a hydrodynamic model.
* Curated infrastructure coordinates are approximate. Replace them with surveyed data.
* Alerts are advisory. **By default an officer has to approve every alert**, because the replay shows that some HIGH alerts
  are false. `HIMSAT_AUTO_DISPATCH_LEVELS=high` sends HIGH alerts without review; we do not recommend it.

## Repository layout

```
himsat/            Python package (ingest, detect, ml, risk, sites, alerts, pipeline, api, cli)
config/            aois.yaml (areas of interest), risk.yaml (risk model, versioned)
data/assets/       curated infrastructure      data/osm/  cached OSM extracts (ODbL)
data/hindcasts/    hindcast reports
web/               MapLibre public map (TypeScript, Vite)
deploy/            container entrypoint         docs/      plan, operations, model card, licences
research/          frozen test protocols, experiments and results      paper/  paper draft and figures
tests/             pytest suite (no network needed)
```

## Licence

Code: Apache-2.0. Data sources and their licences: [docs/DATA_LICENSES.md](docs/DATA_LICENSES.md).
Contains modified Copernicus Sentinel data (2025–2026). © OpenStreetMap contributors.

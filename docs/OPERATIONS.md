# HimSat operations runbook

This runbook is for whoever runs HimSat for a municipality, the disaster authority (NDRRMA/DDMC) or a hydropower operator.

## 1. Deploy

```bash
cp .env.example .env            # set POSTGRES_PASSWORD, HIMSAT_PUBLIC_BASE_URL, channels …
docker compose build
docker compose up -d            # db + api (map on :8000) + worker (monitoring loop)
docker compose exec api himsat admin new-key      # put the printed hash into HIMSAT_ADMIN_API_KEYS, restart api
docker compose exec api himsat aoi init rasuwa-trishuli
```

Optional self-hosted LLM for more natural alert wording:

```bash
docker compose --profile llm up -d ollama
docker compose exec ollama ollama pull qwen2.5:7b-instruct
docker compose exec api himsat admin check       # STAC, LLM, channels, segmenter
```

Without an LLM, alerts use the fixed Nepali/English templates, so the warning system works either way. A native
speaker has not yet checked the Nepali text: have that done before the first real alert.

`config/` is copied into the image. Rebuild the image after changing `aois.yaml` or `risk.yaml`, and copy a roster in with
`docker compose cp config/subscribers.yaml api:/app/config/`.

Without Docker: clone into `/opt/himsat`, run `pip install -e ".[postgres]"` (the `-e` matters: the program finds
`config/`, `data/` and the map in this folder) and `cd web && npm ci && npm run build`, and use the units in
`deploy/systemd/`. In `.env`, set `HIMSAT_DATABASE_URL=postgresql+psycopg://…` (otherwise a SQLite file is used) and
`HIMSAT_LLM_BASE_URL`.

Put a TLS-terminating reverse proxy (nginx, Caddy, Traefik) in front of port 8000; see
`deploy/nginx.conf` for an example with admin rate limiting. Rate-limit
`/api/admin`. The public map must stay reachable over slow mobile links: responses are
gzip-compressed and the map loads only its own JavaScript bundle (≈300 kB gzipped) plus tiles.

## 2. What runs when

| Process | What it does | Cadence |
|---|---|---|
| `worker` (`himsat watch …`) | searches new Sentinel-1/-2 acquisitions per AOI, processes them in time order, reassesses touched sites, issues alerts | every `HIMSAT_SCHEDULE_INTERVAL_MINUTES` (180 in `.env.example`); failed deliveries are repeated every 5 minutes |
| `api` | public map, GeoJSON/CAP feeds, admin review | always |

Over Rasuwa in 2026, Sentinel-1 returned to each orbit about every 12 days. Three orbits cover the area, so some radar
image arrives about every 4–5 days. Sentinel-2 revisits every 2–5 days, but
it is often cloudy in the monsoon. Planetary Computer usually publishes scenes a few hours to a day after
acquisition. A 3-hour cycle therefore catches each new pass soon after publication.

## 3. Alert handling

* **Every alert waits for review** by default. The hindcast shows that some HIGH alerts are false. **A waiting alert reaches
  nobody**, so somebody has to be told at once. Let your monitoring call the duty officer
  - when `himsat_newest_draft_timestamp` in `GET /metrics` changes to a new value (a new alert is waiting, also if others wait already), and
  - as long as `himsat_alerts{status="pending_review",level=~"high.*"}` is above 0. `high_unconfirmed` is a HIGH with little
    confidence, which is issued as MEDIUM.

  Check the queue every day as well.
* `HIMSAT_AUTO_DISPATCH_LEVELS=high` sends HIGH alerts with sufficient confidence without review. We do not recommend it until
  you know your false-alarm rate. Even then some HIGH alerts wait: when the evidence is older than 72 h (a new deployment, a worker that was
  down), when an officer cancelled a warning for that site in the last 7 days, and when an alert is only renewed.
* **MEDIUM**, low-confidence HIGH ("needs confirmation") and all-clear messages wait in the
  **review queue**: map → *Admin*, or `himsat alerts list --status pending_review`.
* The duty officer reads the Nepali and English text, checks the site on the map (outline,
  flow path, evidence chart) and approves or cancels. Approval is logged with the officer's
  name (`approved_by`).
* Every alert records the generator (`template` or `llm:<model>`) and the validator report.
* Repeats: what counts is what people *received*. An alert that has reached nobody stays `approved`, and is tried again until it runs out. While a warning is in force (72 h for HIGH, 7 days for MEDIUM), a
  second one at the same level is made only after 24 h (HIGH) or 72 h (MEDIUM) **and** if the score has risen by at least
  0.10. When it runs out and the site is still dangerous, a renewal waits for review. MEDIUM→HIGH is immediate. A draft
  that nobody received never holds back a warning.
* Drafts disappear from the queue when newer measurements contradict them.
* A warning that has run out (72 h or 7 days after the image) stays in the queue, marked as such. Check the site first. You can
  then send it all the same; the console asks again (`himsat alerts approve ID --user NAME --old-evidence`).
* All-clear: drafted when people were warned and a valid comparison shows that the change is over. It always waits for
  review, is valid for 48 h after its approval, and goes to those who received the warning. Missing or uncertain measurements never lead to an
  all-clear. **Landslide sites get none**: they are assessed only when new change is seen, so their warnings simply run out.
* Cancelling stops the sending at once, but does not tell people who already received the alert. Tell them yourself.
* Failed deliveries are repeated by themselves with growing pauses (5 minutes to 1 hour) as long as the alert is in force
  and nothing newer has gone out, or at once with `himsat alerts retry`. A message that could not be sent because its channel is not set up is noted as
  `skipped` and sent once the channel works. `dispatched` means that at least one message was accepted, or that the alert has no subscribers.
  Check `GET /api/admin/alerts/{id}/deliveries`.
* If an SMS or mail gateway takes a message and does not answer, nobody can know whether it arrived. HimSat sends it once more after
  30 minutes (`unsure`) and then leaves it alone (`unconfirmed`). Webhooks are repeated until they answer; the receiver can recognise a repeat by the alert's `id`.
* **Use PostgreSQL for live alerts** (the container setup does). SQLite is locked while an image is processed, which can take minutes, and
  an approval then fails with "database is busy".

### Recommended subscriber set (Rasuwa example)

| Subscriber | Channels | min level | Area |
|---|---|---|---|
| Gosaikunda, Aamachhodingmo, Uttargaya, Kalika, Naukunda rural municipalities | SMS (ne) + email | medium | municipality polygon |
| DDMC Rasuwa / District Administration Office | SMS (both) + email | medium | district polygon |
| NDRRMA operations centre | webhook + email | medium | all AOIs |
| Hydropower operators (Rasuwagadhi, Upper Trishuli, Chilime/Sanjen …) | SMS + webhook | medium | plant location buffered 2 km |
| Armed Police Force posts, Rasuwagadhi customs | SMS | high | location buffer |
| Trekking lodge associations (Langtang) | SMS (both) | high | valley polygon |

Use the subscriber `area` polygon. A subscriber receives an alert if the site **or any exposed
downstream asset** lies inside their area.

## 4. Monitoring the system itself

* `GET /api/health`: `status` is `degraded` (HTTP 200) when any area monitored in the last 30 days has had no successful
  run within 2 × the schedule interval; `monitoring.areas` names it. Point your uptime checker at this field. Runs in
  which nothing could be processed do not count. Single failed scenes are listed in `GET /api/admin/runs`.
* `GET /metrics` (Prometheus): `himsat_sites{level}`, `himsat_alerts{status}`,
  `himsat_last_run_finished_timestamp{aoi}`, HTTP latency.
  **Alert if the last finished run is older than 2 × the schedule interval.**
* Scenes that fail are marked `failed` in `scenes` (`stats.error` holds the reason) and tried again in later cycles, as
  are scenes that were published late, up to 45 days back. One that keeps failing while others work is tried once a day.
  For older ones run `himsat run <aoi> --start <date>`. One bad scene never stops a cycle. A cycle in which images were waiting
  and none worked is `failed`.

## 5. Validating and tuning

* Run a hindcast over a past event before changing `config/risk.yaml`:
  `himsat hindcast <aoi> --start … --end … --event-time … --event-lon … --event-lat …`.
  Compare alerts, lead times and the number of false alarms. Bump `model_version`.
* After editing `config/risk.yaml` or the feature logic, rebuild a hindcast's assessments and
  alerts from its stored observations in minutes, without re-downloading imagery:
  `himsat reassess <aoi> --hindcast <name>`.
* Speed: the first run over a period downloads imagery (about 1–5 min per acquisition for a
  6-tile AOI). Later runs read the disk cache (`/data/cache`). Size it at roughly 1 GB per AOI-month.
* Velocity baselines need history. A new deployment compares speeds with the recent past (30–150
  days earlier) until it has a year of data. After that it uses the same season last year, which is
  far more reliable in the melt season. To start a new AOI with that baseline, process the previous
  season first: `python scripts/extend_hindcast_baseline.py` before a hindcast, or for live monitoring
  `himsat run <aoi> --backfill --start <one year ago>`. Backfilled alerts are timed as when the data
  arrived and are never sent. Then run `himsat reassess <aoi>` so every assessment uses the full
  history. What is still dangerous then waits in the review queue. The live reassess refuses to run once any alert has been dispatched.
* Thresholds that most affect false alarms: `windows.velocity_min_z`, the watch-cell test in
  `himsat/detect/cells.py` (z ≥ 3 against the site's measured noise floor, ≥ 0.05 m/day,
  ≥ 2× baseline, ≥ 2 orbits), SAR change
  minimum area (`EVENT_MIN_AREA`, `ATTACH_MIN_AREA` in `pipeline/s1.py`), and `ALERT_MIN_DYNAMIC`.
* Curated infrastructure coordinates in `data/assets/curated.geojson` are **approximate**.
  Replace them with surveyed coordinates from the operators.

## 6. Backup and recovery

* PostgreSQL: daily `pg_dump`. Keep `alerts`, `deliveries`, `risk_assessments` for audit.
* Weekly housekeeping: `himsat admin prune` (raster cache > 120 days, velocity fields > 400 days;
  `--dry-run` shows what would go).
* `/data` volume: the raster cache (`cache/`) can be rebuilt. `products/` (S2 composites,
  velocity fields) speeds up change detection and should be backed up weekly.

## 7. InSAR (recommended for slow slope deformation)

Offset tracking raises alarms for motion of at least 5 cm/day. Slower creep (millimetres to centimetres per
month) needs interferometry:

```bash
pip install -e ".[insar]"                         # or build the image with EXTRAS="postgres,insar"
export HIMSAT_INSAR_ENABLED=true HIMSAT_EARTHDATA_USERNAME=... HIMSAT_EARTHDATA_PASSWORD=...
himsat insar pairs rasuwa-lhende --start 2026-08-01    # preview SLC pairs (no login needed)
himsat insar run rasuwa-lhende --start 2026-06-01      # submit jobs, ingest finished products
```

With `HIMSAT_INSAR_ENABLED=true`, every monitoring cycle submits new 12-day pairs and ingests
finished products. HyP3 typically needs 20–60 minutes per job, so InSAR evidence arrives one cycle
later than amplitude evidence. Each interferogram is referenced to stable terrain. Per-site
line-of-sight velocities feed the same significance-gated anomaly test as other velocities
(`insar_ratio`, `insar_mm_month` in `risk.yaml`). Free HyP3 accounts have a monthly job quota:
monitor the AOIs that matter most.

## 8. Slope layer (experimental)

Needs PyTorch: `pip install -e ".[slopes]"`, or build the image with `EXTRAS="postgres,slopes"`.
`HIMSAT_SLOPES_ENABLED=true` adds slope motion and surface change to the map. Run
`himsat slopes update <aoi>` once first: it downloads about four years of radar images per area, which takes
hours. The layer never sends alerts. Treat a marked slope as a reason to look at other data, and never treat an
unmarked slope as safe ([tests](MODEL_CARD.md#experimental-slope-layer)). When the archive changes, for example
with a new satellite, the command lists the dates it levelled.
From its first run on, every radar pass is appended once to `products/<aoi>/slopes/passes.jsonl`, with its alarms or without any.
Keep this file: it is the record for judging the layer later.

## 9. Known limitations

* Speeds are only measured between images with the same satellite and slices. After a change of either, an orbit
  has no speed for the first 12 days and fewer pairs for 36 days.
* Even images of one satellite with the same slices can sit metres apart on steep slopes: the archive placed the
  Sentinel-1D images of July 2026 in two different positions, back and forth. This can cause false speed alarms
  ([log](RESEARCH_LOG.md)).
* Sentinel-1 amplitude offset tracking raises alarms for at least 5 cm/day over ~1 km² after stacking.
  Slower creep (mm/month) needs the optional InSAR step (section 7). InSAR loses coherence on
  fast-changing snow and ice surfaces, so it complements offset tracking rather than replacing it.
* Optical change detection needs clear sky. During the monsoon, radar carries the monitoring.
* Lake outlines below ~0.005 km² are not tracked.
* The Hindcast tab is empty in Docker until you copy reports into `/data/hindcasts`.
* The trained Prithvi file is not in the repository. Train it with `himsat ml train`; otherwise the rules are used.
* Downstream arrival times use a constant wave speed per hazard type, so they are indicative
  only. They are not a hydrodynamic model.

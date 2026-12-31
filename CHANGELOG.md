# Changelog

All notable changes to HimSat Engine are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/). The risk model has its own version (`model_version` in
`config/risk.yaml`). It is stored with every assessment, so alerts can always be traced to the rules
that produced them.

## [Unreleased]

### Added
- Experimental slope layer for motion and surface change (`himsat slopes update <aoi>`, `/api/slopes`, a map
  toggle; off by default). In clean tests it missed every real failure, so it never sends alerts and does not
  change the risk score. See the model card.
- Handling of changes in the radar archive: a new geocoding or a new satellite (Sentinel-1C, 1D) moves steep
  slopes by metres in the images. The slope layer finds these changes and levels them.
- Elevation data are cached on disk, with a public mirror as fallback when the catalogue is down.
- `himsat run --backfill` loads history into the live database: results are timed as when the data
  arrived, and nothing is sent. `himsat reassess <aoi>` now also works on the live database until the
  first alert has been dispatched, and only touches that AOI.
- Same-season velocity baselines. Glacier and slope speeds are compared with the same ±30 days one
  year earlier, so normal summer speed-ups are not flagged as acceleration.
- `scripts/extend_hindcast_baseline.py`, which adds an earlier radar season to an existing hindcast.
- Final Rasuwa hindcast (risk model `2026.12-9`, 31 December 2026) with a 2025 baseline season: no precursor was detectable by offset tracking, 2
  false alarms in six months, first alert 5.1 days after the event. Two computers gave the same alerts.
  The earlier apparent warning was a normal summer speed-up. The first optical image with a change near the
  source was taken 26 h after the event, the first radar image 58 h after it. See the README.
- An evaluation summary in hindcast reports and in the replay view: whether there was a warning near
  the source, the lead time, alerts elsewhere and post-event detection time.
- Optional InSAR (ASF HyP3) line-of-sight velocities for mm-scale creep.
- YAML subscriber roster import and an example Rasuwa–Trishuli roster.
- A health endpoint that reports data freshness, a `prune` command, and daily housekeeping in
  `watch`.
- nginx and systemd deployment examples, plus a contributing guide and security policy.

### Changed
- Alerts after a second independent review. An alert counts as received only once somebody has it; until then it stays `approved` and is tried again.
  HIGH with little confidence is no longer hidden behind a waiting MEDIUM. An officer can send an alert whose evidence is old after a
  second confirmation. A gateway that does not answer gets a message twice at most (it could be dozens of times). All-clears go to those who
  were warned. `redispatch` obeys the same rules as normal sending. `himsat reassess` on a live database no longer marks alerts as sent.
- `/metrics`: `himsat_alerts` has the labels level, kind and expired, empty groups disappear, and `himsat_newest_draft_timestamp` is new.
- Database: new column `alerts.cancelled_at` (`himsat db upgrade`).
- The README, the map and the alert texts describe HimSat as monitoring, not as early warning: it ranks sites and shows
  changes after an event. It has not predicted a slope failure.
- **Every alert now waits for an officer by default**, also HIGH ones. To keep the old behaviour, set
  `HIMSAT_AUTO_DISPATCH_LEVELS=high`.
- Hindcasts assume that an officer approves every alert at once. So a danger that lasts counts once, with updates listed separately, and repeats and all-clears
  follow as in live use.
- Monitoring prepares several map tiles at the same time (`HIMSAT_COMPUTE_WORKERS`). Results do not depend on the number.
- Risk model `2026.12-9`: pairs that share one radar image count as one measurement of a speed-up, and a scar seen from
  several orbits counts once. Images whose slices lie more than 0.5 km apart (before: 5 km) are never paired for speed.
- Every alert says that the signal is not yet confirmed on the ground, also HIGH ones.
- Risk model `2026.12-8`: speeds are only measured between images with the same satellite and the same
  cutting of the orbit into slices. In the open archive, other pairs sit metres apart on steep slopes, which looked
  like motion.
- Velocity significance tests use each site's measured repeatability as a noise floor and count
  independent acquisitions instead of pairs (risk model `2026.10-7`). In the Rasuwa hindcast this cut
  pre-event false alarms from 15 to 2.
- Fast velocity hotspots need cross-orbit confirmation and good correlation.
- Barrier-lake detection needs a confirmed mass movement and ground that was dry before.
- Radar lake areas are ignored when the known outline no longer looks like water (wind, ice cover).
- Optical crack length no longer adds to the risk score (weight 0) after it caused false alarms in the
  hindcast.
- Hindcast reports count only alerts within 2 km of the source and in the 30 days before the event as
  a warning. Every other pre-event alert counts as a potential false alarm.

### Fixed
- Slope layer (experimental): the radar geometry was wrong. Sliding ground was searched for along a path up to twice as long as
  the real one, so stated limits in metres were too optimistic. Slopes in layover and shadow are now left out. All tests
  were computed again: the layer still missed every event, and sees less than stated before (docs/RESEARCH_LOG.md, finding 14).
- Slope layer: the log for the prospective test now holds every radar pass, also those without an alarm (`passes.jsonl`).
- The test suite and the public checks failed without PyTorch. It is now optional there and declared as the extra `slopes`.
- Nepali output no longer crashes when it is piped on Windows. `himsat serve` listens on this computer only by default.
- The example roster has no numbers that could be dialled any more. Two web packages with known vulnerabilities are updated.
- Map: a stopped system looked like a quiet day. The page now shows when monitoring last worked, warns when that is too long
  ago, and loads new alerts every five minutes. Late answers can no longer put one view's data into another.
- Map: "Low" is no longer green, and a note says that it does not mean safe. False alarms in the replay are not shown as
  lead time any more, and the replay shows no site before it was found.
- Map: arrival times and names in Nepali, one dot per site, the result of sending an alert, a slider that works with the
  keyboard, all dates in Nepal time, and labels for every form field.
- Sending: an SMS gateway timeout, or any later error in the same scene, erased the alert and the record of messages
  already sent. Alerts are now saved first. Every message is claimed before it goes out, so that two processes cannot send it
  twice, and failed ones are repeated as long as the alert is in force. Cancelling stops the sending at once.
- An old HIGH alert, even one that was never sent, silenced later HIGH alerts of the same site for ever. Alerts are now
  compared with what people received: a danger that returns gives a new alert, one that persists is renewed for review, and a
  level that wavers does not repeat the warning.
- People who had been warned did not always get an all-clear, also at lakes that stay dangerous without changing. After a
  cancelled alert, the next one waits for review. Expired warnings cannot be approved, and outdated drafts leave the queue.
- Evidence older than the alert's lifetime (a new deployment, a worker that was down) is held for review instead of being
  sent as a current warning.
- Missing measurements lowered a site's level and could draft an all-clear. Now neither happens without recent data.
- Scenes that failed, or were published after a newer one was processed, were never processed. Live monitoring now
  returns to them for 45 days, and a landslide can also be confirmed by an image that arrives late.
- A pond next to a lake could overwrite the lake's area and outline, and a lake cut in two by ice or a map tile seemed to shrink. A landslide-dammed lake was missed when the optical
  image came before the radar confirmation.
- Sites found while OpenStreetMap was unreachable kept an empty list of places at risk.
- `/api/health` counted runs in which every scene failed, and one healthy area hid a dead one.
- An empty LLM reply lost the alert instead of falling back to the template.
- Alerts could overstate the time people have. "A flood could reach ... in as little as 36 minutes" named the first town,
  power plant or border crossing, and left out lodges that the same flood would reach within a minute. The
  soonest place is now always named.
- Copying `.env.example` to `.env` stopped every command, because comma-separated lists were read as JSON.
- Hindcast reports credited every detection after an event to radar. The 26 h given for the Rasuwa event was an optical
  image; radar followed at 58 h. Reports now name the sensor and say how often such changes appeared without an event.
- A cut-off download no longer loses its scene. GDAL kept the incomplete part and gave it back on every retry of the
  same address, until the process was restarted; retries now use a new address.
- A damaged file in the image cache no longer blocks its scene for ever: it is fetched again. Two processes that
  share the cache no longer write into the same temporary file, which was one way to damage it.
- The first requests to a new SQLite database no longer fail with "database is locked".
- Planetary Computer URLs are re-signed on every read attempt, so long runs survive token expiry.
- Scenes are retried after transient remote-read failures.

## [1.0.0] - 2026-10-01

First complete release: ingest, segmentation (rules, Prithvi-EO-2.0 and SAM), lake mapping, Sentinel-1
offset tracking and watch cells, SAR and optical change detection, downstream exposure, explainable
risk, validated bilingual alerts (LLM optional), multi-channel dispatch, CAP 1.2/Atom feeds, public map,
hindcast replay, Docker deployment and CI.

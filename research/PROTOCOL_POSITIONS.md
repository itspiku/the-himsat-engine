# Protocol 3: rejecting image pairs across a position change of the archive

Written on 31 December 2026, before any of the measurements below were looked at. See finding 13 in the
[log](../docs/RESEARCH_LOG.md).

## What was already known, and therefore can bias this

The two false alarms of July 2026 at Rasuwa come from Sentinel-1D pairs across a position change. We had seen, for Rasuwa in
2025 and 2026, the spread of the cell displacements of each pair (0.2 – 0.5 m without and 0.8 – 1.6 m with a change), and
its ratio to the pair's own error (about 0.25 – 0.5 and 0.6 – 0.9). **The idea for the measure comes from these images. Its limit
must not.** Rasuwa 2026 is therefore not a test of this rule; a success there proves little.

## Measure

For each pair of one satellite and one slice cut that passes the present quality check:

    q = spread of the downslope displacement over all ~1 km² cells (1.4826 x MAD) / median formal error of the cells

The formal error comes from the match noise on stable, gentle ground. Snow and lost correlation raise both numbers. A change
of position moves steep ground only and raises q. A pair is rejected for speed if q > L.

## Labels, independent of q

On each track, images are compared through pairs that share no image, less than 200 days apart. Pair A is *artificial* if its
displacement map has a rank correlation below −0.5 with the map of another pair that shares no image with it (at least 30
common cells): slopes do not move back uphill. A pair is *clean* if all its correlations lie between −0.3 and 0.5. Other pairs are not labelled.

## Choice of L

Development data: Blatten January 2022 – May 2025, Piz Scerscen 2022 – 2024, Brienz 2020 – 2023, Chamoli 2019 – 2021, Khumbu 2022 – 2025.
L is the 95 % quantile of q over the *clean* pairs of all areas together, rounded up to one decimal. So 5 % of good pairs are given up. No other
setting is tried.

## Tests, once each

1. Khumbu 2026 (Sentinel-1A and 1D, not looked at before): share of artificial and of clean pairs that L rejects.
2. Lhende 2022 – 2025: the same.

**The rule is adopted if, in both tests together, it rejects at least 70 % of the artificial and at most 15 % of the clean
pairs.** If fewer than 10 artificial pairs exist in the tests, the result is "not testable" and the rule is not adopted. Then the change is applied to the
alerting pipeline with a new model version, and the Rasuwa replay is repeated and reported whatever it shows. If the rule fails, it is
recorded as failed and nothing changes.

## Result (31 December 2026): passed, narrowly; not in use

Limit from the development areas: q > 0.5 (`results/positions_rule.json`).

| | Rejected artificial pairs | Rejected clean pairs |
|---|---|---|
| Needed | at least 70 % | at most 15 % |
| Khumbu 2026 | 9 of 10 | 3 of 111 |
| Lhende 2022 – 2025 | 330 of 471 | 0 of 291 |
| **Both** | **339 of 481 (70.5 %)** | **3 of 402 (0.7 %)** |

By the rule above the filter is adopted. It is a narrow pass: three pairs fewer and it would have failed, and almost all test pairs come from one area. In the
development areas the same limit rejects only 639 of 1,344 artificial pairs (48 %), and at Piz Scerscen 4 of 341. So it does not work everywhere.

This text also says that the filter is then built into the alerting pipeline and the Rasuwa replay repeated. **That has not been done.** On the same day the project
stopped work on motion between image pairs, because it does not show slope failures in time. The monitoring does not use the filter, and the two false alerts of July 2026 remain in the replay. If
it is ever built in, the replay has to be repeated and reported, whatever it shows.

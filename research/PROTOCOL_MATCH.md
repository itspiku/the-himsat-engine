# Protocol 2: loss of match before failure

Written on 31 December 2026, before this measure was computed for any held-out event.

**Origin, stated plainly.** After the slip measure had missed Blatten, the raw series there were inspected
(`source_view.py`). On track 139 the match at the source fell from 0.80 to about 0.5 in the last three weeks,
while the scene fell from 0.75 to 0.68. The idea therefore comes from a held-out event. **Blatten cannot
count as a test of it.** For Brienz the raw match near the source was seen as well, and was flat.

**Hypothesis.** A slope that is about to fail stops looking like its reference image more than its
surroundings of the same height and facing direction do.

**Measure.** `match_loss.LossScene`: height of the peak of the stacked curve of a 900 m unit, negated and times
20; per pass, a robust fit on height (cubic) and slope direction is removed; then exactly the scoring, the
short average (3 passes), the own spread and the network threshold of the first protocol, with the same
constants. Nothing was tuned: this is the first version that was run.

**Development result (2023, budget 5).** Alarm passes per year: Lhende 1.3 (0.03 – 7.4), Khumbu 6.6
(2.2 – 15.5). Simulated change of 30 % of the surface over 48 days found: 56 % and 31 %. 50 %: 74 % and 51 %.

**Tests**

1. Audit: Lhende and Khumbu 2024 – 2025, alarm passes per year at budgets 2, 5, 10, 20.
2. Events, same points, radius (1 km), window (90 days), chance rate and modes as before: Rasuwa (levelled),
   Chamoli (strict), Piz Scerscen (strict). These three are the test. Blatten (levelled) and Brienz (strict)
   are reported, marked as seen.
3. Rank of the source among random places (`source_rank.py`).

**Decision rule.** Detected = an alarm within 1 km in the last 90 days at budget 5. The hypothesis is supported
only if at least two of the three clean events are detected. One detection is reported with its chance rate as
inconclusive. All results are reported. The rule is not changed afterwards; what it finds from 1 January 2027
on is its prospective test.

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

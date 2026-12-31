# HimSat hindcast — Rasuwa – Lhende Khola & Langtang (hindcast focus)

Replay window: 2026-03-01 05:45 NPT → 2026-09-10 05:45 NPT  
Real event: **2026-08-26 08:37 NPT** at 28.2881N 85.5282E  
Acquisitions processed: 45 Sentinel-1, 71 Sentinel-2 (1 skipped as cloudy/no coverage, 0 failed)  
Risk model: `2026.12-9`

## Summary

- **Warned before the event:** no (no MEDIUM/HIGH alert within 2 km of the source in the 30 days before). Highest pre-event status within 2 km: LOW.
- **Pre-event alerts elsewhere** (potential false alarms; by default every alert waits for an officer): 2 (1 HIGH, 1 MEDIUM).
- **First confident change near the source after the event, optical (Sentinel-2):** image taken 26 h after it, 1 patch, 0.08 km² within 5 km. Such patches also appear without an event: 2 of 67 earlier passes had one, at most 0.30 km² in a pass.
- **First confident change near the source after the event, radar (Sentinel-1):** image taken 58 h after it, 9 patches, 2.82 km² within 5 km. Such patches also appear without an event: 14 of 41 earlier passes had one, at most 1.38 km² in a pass.

## Alerts the system would have issued

| available | relative to the event | site | level | kind | handling | generator |
|---|---|---|---|---|---|---|
| 2026-07-14 11:55 NPT | 1028.7 h before | LHD-G0044 | MEDIUM | alert | waits for an officer | template |
| 2026-07-14 11:55 NPT | 1028.7 h before | LHD-S0003 | HIGH | alert | waits for an officer | template |
| 2026-07-19 12:03 NPT | 908.6 h before | LHD-G0044 | LOW | all_clear | waits for an officer | template |
| 2026-07-19 12:03 NPT | 908.6 h before | LHD-S0003 | HIGH | update | waits for an officer | template |
| 2026-07-31 12:03 NPT | 620.6 h before | LHD-S0003 | LOW | all_clear | waits for an officer | template |
| 2026-08-31 11:55 NPT | 123.3 h after | LHD-M0001 | MEDIUM | alert | waits for an officer | template |
| 2026-09-10 00:06 NPT | 351.5 h after | LHD-M0001 | MEDIUM | update | waits for an officer | template |

Alerts before the event: **2** new, 1 updates, 2 all-clears. After it: **1** new, 1 updates, 0 all-clears.

## Sites near the event source

### LHD-G0049 — Glacier LHD-G0049 (glacier, 0.07 km from source)

Highest pre-event assessment: **LOW** (score 0.00) at 2026-03-05 10:42 NPT

| pair end | downslope v (m/day) | ±SE | coverage |
|---|---|---|---|
| 2026-08-24 06:03 NPT | +0.079 | 0.052 | 1.00 |
| 2026-08-24 06:03 NPT | +0.122 | 0.028 | 1.00 |
| 2026-08-28 18:06 NPT | +0.018 | 0.088 | 0.50 |
| 2026-08-28 18:06 NPT | -0.044 | 0.047 | 0.36 |
| 2026-08-28 18:06 NPT | -0.087 | 0.037 | 0.59 |
| 2026-08-31 05:55 NPT | -0.058 | 0.105 | 0.68 |
| 2026-08-31 05:55 NPT | +0.012 | 0.047 | 0.82 |
| 2026-08-31 05:55 NPT | +0.034 | 0.045 | 0.82 |
| 2026-09-05 06:03 NPT | +0.207 | 0.092 | 0.64 |
| 2026-09-05 06:03 NPT | +0.077 | 0.053 | 0.77 |
| 2026-09-05 06:03 NPT | +0.112 | 0.037 | 0.68 |
| 2026-09-09 18:06 NPT | -0.127 | 0.081 | 1.00 |
| 2026-09-09 18:06 NPT | -0.055 | 0.050 | 0.45 |
| 2026-09-09 18:06 NPT | -0.148 | 0.036 | 0.50 |

### LHD-M0002 — Landslide near Jiangda (LHD-M0002) (landslide, 1.79 km from source)


### LHD-L0028 — Glacial lake near Lirung Glacier (LHD-L0028) (glacial_lake, 2.31 km from source)

Highest pre-event assessment: **LOW** (score 0.00) at 2026-03-10 10:41 NPT

### LHD-G0047 — Lirung Glacier (glacier, 2.32 km from source)

Highest pre-event assessment: **LOW** (score 0.06) at 2026-03-05 10:42 NPT
- The source area is very steep (29°)

| pair end | downslope v (m/day) | ±SE | coverage |
|---|---|---|---|
| 2026-08-24 06:03 NPT | +0.029 | 0.018 | 0.99 |
| 2026-08-24 06:03 NPT | -0.000 | 0.010 | 0.99 |
| 2026-08-28 18:06 NPT | +0.052 | 0.026 | 0.95 |
| 2026-08-28 18:06 NPT | +0.014 | 0.014 | 0.94 |
| 2026-08-28 18:06 NPT | +0.019 | 0.011 | 0.96 |
| 2026-08-31 05:55 NPT | +0.061 | 0.030 | 0.99 |
| 2026-08-31 05:55 NPT | +0.022 | 0.014 | 0.98 |
| 2026-08-31 05:55 NPT | +0.045 | 0.014 | 0.97 |
| 2026-09-05 06:03 NPT | +0.006 | 0.027 | 0.99 |
| 2026-09-05 06:03 NPT | -0.008 | 0.016 | 0.97 |
| 2026-09-05 06:03 NPT | -0.008 | 0.011 | 0.98 |
| 2026-09-09 18:06 NPT | +0.033 | 0.028 | 0.93 |
| 2026-09-09 18:06 NPT | +0.024 | 0.015 | 0.94 |
| 2026-09-09 18:06 NPT | +0.024 | 0.011 | 0.96 |

### LHD-G0048 — Glacier LHD-G0048 (glacier, 2.78 km from source)

Highest pre-event assessment: **LOW** (score 0.20) at 2026-03-05 10:42 NPT
- The source area is very steep (46°)

| pair end | downslope v (m/day) | ±SE | coverage |
|---|---|---|---|
| 2026-08-24 06:03 NPT | -0.066 | 0.017 | 0.99 |
| 2026-08-24 06:03 NPT | +0.006 | 0.009 | 1.00 |
| 2026-08-28 18:06 NPT | +0.000 | 0.025 | 1.00 |
| 2026-08-28 18:06 NPT | +0.003 | 0.013 | 0.99 |
| 2026-08-28 18:06 NPT | +0.006 | 0.010 | 0.98 |
| 2026-08-31 05:55 NPT | -0.057 | 0.030 | 0.99 |
| 2026-08-31 05:55 NPT | +0.002 | 0.014 | 0.99 |
| 2026-08-31 05:55 NPT | -0.010 | 0.013 | 1.00 |
| 2026-09-05 06:03 NPT | +0.070 | 0.026 | 0.99 |
| 2026-09-05 06:03 NPT | -0.036 | 0.015 | 0.98 |
| 2026-09-05 06:03 NPT | -0.025 | 0.011 | 0.98 |
| 2026-09-09 18:06 NPT | -0.002 | 0.027 | 0.98 |
| 2026-09-09 18:06 NPT | +0.006 | 0.014 | 1.00 |
| 2026-09-09 18:06 NPT | +0.003 | 0.010 | 0.98 |

### LHD-L0006 — Glacial lake near Lirung Glacier (LHD-L0006) (glacial_lake, 2.94 km from source)

Highest pre-event assessment: **LOW** (score 0.16) at 2026-03-26 06:04 NPT
- Lake grew 44% in about a month

### LHD-G0034 — Glacier LHD-G0034 (glacier, 3.27 km from source)

Highest pre-event assessment: **LOW** (score 0.20) at 2026-03-05 10:42 NPT
- The source area is very steep (43°)

| pair end | downslope v (m/day) | ±SE | coverage |
|---|---|---|---|
| 2026-08-24 06:03 NPT | -0.028 | 0.080 | 1.00 |
| 2026-08-24 06:03 NPT | -0.002 | 0.031 | 1.00 |
| 2026-08-28 18:06 NPT | -0.022 | 0.081 | 1.00 |
| 2026-08-28 18:06 NPT | +0.003 | 0.049 | 1.00 |
| 2026-08-28 18:06 NPT | -0.005 | 0.032 | 1.00 |
| 2026-08-31 05:55 NPT | -0.041 | 0.101 | 1.00 |
| 2026-08-31 05:55 NPT | -0.000 | 0.046 | 1.00 |
| 2026-08-31 05:55 NPT | -0.001 | 0.041 | 1.00 |
| 2026-09-05 06:03 NPT | +0.056 | 0.115 | 1.00 |
| 2026-09-05 06:03 NPT | -0.006 | 0.056 | 1.00 |
| 2026-09-05 06:03 NPT | -0.007 | 0.038 | 1.00 |
| 2026-09-09 18:06 NPT | +0.025 | 0.084 | 1.00 |
| 2026-09-09 18:06 NPT | -0.000 | 0.047 | 1.00 |
| 2026-09-09 18:06 NPT | +0.012 | 0.033 | 1.00 |

### LHD-G0010 — Kimshung Glacier (glacier, 3.62 km from source)

Highest pre-event assessment: **LOW** (score 0.00) at 2026-03-05 10:42 NPT

| pair end | downslope v (m/day) | ±SE | coverage |
|---|---|---|---|
| 2026-08-24 06:03 NPT | +0.101 | 0.021 | 0.99 |
| 2026-08-24 06:03 NPT | +0.015 | 0.011 | 0.99 |
| 2026-08-28 18:06 NPT | +0.006 | 0.031 | 0.94 |
| 2026-08-28 18:06 NPT | +0.025 | 0.017 | 0.89 |
| 2026-08-28 18:06 NPT | +0.020 | 0.013 | 0.94 |
| 2026-08-31 05:55 NPT | +0.144 | 0.037 | 0.94 |
| 2026-08-31 05:55 NPT | +0.035 | 0.018 | 0.92 |
| 2026-08-31 05:55 NPT | +0.079 | 0.017 | 0.91 |
| 2026-09-05 06:03 NPT | -0.023 | 0.031 | 0.99 |
| 2026-09-05 06:03 NPT | +0.039 | 0.019 | 0.99 |
| 2026-09-05 06:03 NPT | +0.035 | 0.013 | 0.99 |
| 2026-09-09 18:06 NPT | +0.036 | 0.035 | 0.86 |
| 2026-09-09 18:06 NPT | +0.042 | 0.018 | 0.90 |
| 2026-09-09 18:06 NPT | +0.028 | 0.013 | 0.86 |

### LHD-S0003 — Unstable slope near Lirung Glacier (LHD-S0003) (slope, 4.11 km from source)

Highest pre-event assessment: **HIGH** (score 0.71) at 2026-07-14 05:55 NPT
- Ice/rock is moving 6.5× faster than normal

| pair end | downslope v (m/day) | ±SE | coverage |
|---|---|---|---|
| 2026-08-24 06:03 NPT | +0.296 | 0.051 | 1.00 |
| 2026-08-24 06:03 NPT | -0.041 | 0.028 | 1.00 |
| 2026-08-28 18:06 NPT | +0.136 | 0.086 | 1.00 |
| 2026-08-28 18:06 NPT | +0.055 | 0.049 | 1.00 |
| 2026-08-28 18:06 NPT | +0.053 | 0.036 | 1.00 |
| 2026-08-31 05:55 NPT | +0.326 | 0.088 | 1.00 |
| 2026-08-31 05:55 NPT | +0.027 | 0.043 | 1.00 |
| 2026-08-31 05:55 NPT | +0.118 | 0.040 | 1.00 |
| 2026-09-05 06:03 NPT | -0.319 | 0.079 | 1.00 |
| 2026-09-05 06:03 NPT | +0.114 | 0.047 | 1.00 |
| 2026-09-05 06:03 NPT | +0.027 | 0.032 | 1.00 |
| 2026-09-09 18:06 NPT | +0.077 | 0.093 | 1.00 |
| 2026-09-09 18:06 NPT | +0.066 | 0.050 | 1.00 |
| 2026-09-09 18:06 NPT | +0.056 | 0.036 | 1.00 |

### LHD-L0093 — Glacial lake near Qusumdo (LHD-L0093) (glacial_lake, 4.16 km from source)

Highest pre-event assessment: **LOW** (score 0.00) at 2026-08-09 10:32 NPT

### LHD-L0004 — Glacial lake near Kimshung Glacier (LHD-L0004) (glacial_lake, 4.5 km from source)

Highest pre-event assessment: **LOW** (score 0.02) at 2026-03-26 06:04 NPT

### LHD-L0024 — Glacial lake near Lirung Glacier (LHD-L0024) (glacial_lake, 4.6 km from source)

Highest pre-event assessment: **LOW** (score 0.00) at 2026-03-07 10:47 NPT

### LHD-L0031 — Glacial lake near Lirung Glacier (LHD-L0031) (glacial_lake, 4.81 km from source)

Highest pre-event assessment: **LOW** (score 0.00) at 2026-04-11 10:32 NPT

### LHD-L0015 — Glacial lake near Lirung Glacier (LHD-L0015) (glacial_lake, 4.91 km from source)

Highest pre-event assessment: **LOW** (score 0.18) at 2026-04-21 10:32 NPT
- Lake grew 42% in about a month

## Largest mass-movement detections (Sentinel-1 backscatter change)

| detected | pre-image | location | area km² | distance to source km | confidence |
|---|---|---|---|---|---|
| 2026-05-05 18:07 NPT | 2026-04-23 18:07 NPT | 28.2875N 85.5983E | 55.244 | 6.87 | 0.50 |
| 2026-05-05 18:07 NPT | 2026-04-23 18:07 NPT | 28.3777N 85.5459E | 32.365 | 10.06 | 0.50 |
| 2026-05-05 18:07 NPT | 2026-04-23 18:07 NPT | 28.2648N 85.4692E | 28.244 | 6.33 | 0.50 |
| 2026-05-05 18:07 NPT | 2026-04-23 18:07 NPT | 28.3951N 85.6579E | 24.017 | 17.36 | 0.50 |
| 2026-03-22 10:32 NPT | 2026-03-20 05:45 NPT | 28.1371N 85.3943E | 17.592 | 21.25 | 0.65 |
| 2026-05-05 18:07 NPT | 2026-04-23 18:07 NPT | 28.3701N 85.4890E | 14.894 | 9.85 | 0.50 |
| 2026-03-20 10:41 NPT | 2026-03-17 05:45 NPT | 28.2991N 85.4176E | 11.989 | 10.91 | 0.61 |
| 2026-04-04 10:42 NPT | 2026-03-30 05:45 NPT | 28.3554N 85.3686E | 11.592 | 17.31 | 0.57 |
| 2026-05-05 18:07 NPT | 2026-04-23 18:07 NPT | 28.1657N 85.4904E | 10.931 | 14.03 | 0.50 |
| 2026-04-01 10:32 NPT | 2026-03-30 05:45 NPT | 28.3786N 85.4604E | 10.154 | 12.01 | 0.58 |

## Example alert text

**मध्यम जोखिम: हिमनदी LHD-G0044 बाट हिमपहिरो र लेदोसहितको बाढीको खतरा**

```
मध्यम जोखिम — हिमनदी LHD-G0044 (हिमनदी, ५३७९ मिटर)
स्याटेलाइटले देखाएको परिवर्तन (२०२६-०७-१४ ०५:५५ नेपाली समय):
- हिउँ/चट्टान सामान्यभन्दा ३.२ गुणा छिटो सरिरहेको छ
बाढी १६ मिनेटभित्रै Yangrima PRA V पुग्न सक्छ।
तल्लो तटीय क्षेत्रमा जोखिममा: Yangrima PRA V (~१६ मिनेट), Shree Chhetrapaleshwori Higher Secondary School (~२३ मिनेट), Bhothang Road (~२९ मिनेट), मेलम्ची (~२९ मिनेट)।
के गर्ने: सतर्क रहनुहोस्। नदी किनारमा अनावश्यक समय नबिताउनुहोस्, नजिकको अग्लो सुरक्षित स्थान पहिल्यै थाहा पाउनुहोस् र आधिकारिक निर्देशन पालना गर्नुहोस्। सम्बन्धित निकायले स्थलगत पुष्टि गरी सुरक्षित स्थानान्तरणको योजना तयार राख्नुहोस्।
यो स्याटेलाइट संकेत स्थलगत रूपमा पुष्टि भइसकेको छैन।
यो स्याटेलाइट तस्बिरमा आधारित स्वचालित सूचना हो (HimSat)। स्थानीय प्रशासनको निर्देशन पालना गर्नुहोस्। आपतकालीन सम्पर्क: १००।
विस्तृत विवरण र नक्सा: http://localhost:8000/#site=LHD-G0044
```

**MEDIUM RISK: ice avalanche and debris flood threat from Glacier LHD-G0044**

```
MEDIUM RISK — Glacier LHD-G0044 (glacier, 5379 m, 28.1472N 85.6677E)
What the satellites show (as of 2026-07-14 05:55 NPT):
- Ice/rock is moving 3.2× faster than normal
A flood could reach Yangrima PRA V in as little as 16 minutes.
At risk downstream: Yangrima PRA V (~16 min), Shree Chhetrapaleshwori Higher Secondary School (~23 min), Bhothang Road (~29 min), Melamchi (~29 min).
What to do: Stay alert. Avoid spending time near the river, know your nearest high ground, and follow official instructions. Authorities: verify on the ground and prepare evacuation plans.
Satellite signal not yet confirmed on the ground.
Satellite-based alert (HimSat Engine). Follow local authorities. Emergency: 100.
Details and map: http://localhost:8000/#site=LHD-G0044
```


# Calibration sample 2026-11-24: 18 theses of 18 names

| Symbol | Source | Bucket (rank, score) | Direction | Conviction | Cap | p10 / p50 / p90 | Horizon | Balance | Low-quality inputs | Cost USD | Seconds |
|---|---|---|---|---|---|---|---|---|---|---|---|
| ADI | stage-36 run 2026-12-10 | bottom (21, -1.47) | SHORT | 0.60 | 0.83 | -18% / -5% / +8% | 30 | -0.80 | - | 0.1024 | 176.4 |
| CL | stage-36 run 2026-12-10 | top (495, +3.32) | FLAT | 0.25 | 0.47 | -12% / +0% / +12% | 63 | -0.20 | technical | 0.1062 | 160.4 |
| EVRG | stage-36 run 2026-12-10 | middle (238, -0.19) | FLAT | 0.15 | 0.55 | -6% / +0% / +6% | 21 | +0.33 | - | 0.1072 | 225.1 |
| EXC | stage-36 run 2026-12-10 | middle (262, -0.14) | LONG | 0.30 | 0.49 | -6% / +2% / +9% | 15 | +0.23 | - | 0.0993 | 185.3 |
| GD | stage-38 run | middle (270, -0.13) | LONG | 0.40 | 0.62 | -10% / +2% / +18% | 63 | +0.45 | - | 0.0523 | 158.9 |
| HAS | stage-38 run | top (471, +1.79) | FLAT | 0.30 | 0.59 | -8% / +0% / +10% | 21 | -0.40 | - | 0.0553 | 160.6 |
| HBAN | stage-38 run | middle (230, -0.21) | FLAT | 0.20 | 0.49 | -15% / +0% / +15% | 42 | +0.23 | - | 0.0514 | 130.2 |
| ILMN | stage-38 run | top (479, +2.00) | FLAT | 0.25 | 0.95 | -20% / +0% / +20% | 21 | +1.00 | - | 0.0515 | 142.0 |
| IR | stage-38 run | bottom (37, -1.25) | LONG | 0.40 | 0.49 | -10% / +3% / +18% | 60 | +0.23 | - | 0.0502 | 124.3 |
| ITW | stage-38 run | top (455, +1.45) | LONG | 0.40 | 0.45 | -8% / +1% / +12% | 63 | +0.17 | news | 0.0467 | 124.2 |
| KDP | stage-38 run | bottom (13, -1.64) | FLAT | 0.20 | 0.55 | -12% / +0% / +12% | 21 | +0.33 | - | 0.0489 | 117.4 |
| MRNA | stage-38 run | bottom (29, -1.35) | LONG | 0.35 | 0.49 | -30% / +5% / +40% | 35 | +0.23 | - | 0.0572 | 164.0 |
| NI | stage-38 run | middle (254, -0.15) | LONG | 0.35 | 0.49 | -8% / +2% / +10% | 42 | +0.23 | news | 0.0471 | 119.6 |
| NVDA | stage-38 run | top (487, +2.43) | LONG | 0.55 | 0.71 | -40% / +5% / +50% | 63 | +0.60 | sentiment | 0.0585 | 135.0 |
| PM | stage-38 run | top (463, +1.67) | LONG | 0.45 | 0.61 | -10% / +3% / +15% | 63 | +0.43 | - | 0.0481 | 112.0 |
| Q | stage-38 run | bottom (5, -1.96) | FLAT | 0.25 | 0.52 | -20% / +0% / +20% | 21 | +0.29 | - | 0.0543 | 134.0 |
| RSG | stage-38 run | middle (246, -0.16) | LONG | 0.55 | 0.95 | -8% / +2% / +12% | 60 | +1.00 | - | 0.0524 | 126.7 |
| WYNN | stage-38 run | bottom (45, -1.16) | FLAT | 0.20 | 0.51 | -12% / +0% / +12% | 42 | +0.27 | - | 0.0586 | 151.9 |

```json
{
  "day": "2026-11-24",
  "names_picked": 18,
  "theses": 18,
  "failed": [],
  "direction_mix": {
    "SHORT": 1,
    "FLAT": 8,
    "LONG": 9
  },
  "direction_by_bucket": {
    "bottom": {
      "LONG": 2,
      "SHORT": 1,
      "FLAT": 3
    },
    "middle": {
      "LONG": 4,
      "SHORT": 0,
      "FLAT": 2
    },
    "top": {
      "LONG": 3,
      "SHORT": 0,
      "FLAT": 3
    }
  },
  "nonflat": 10,
  "nonflat_convictions": [
    0.3,
    0.35,
    0.35,
    0.4,
    0.4,
    0.4,
    0.45,
    0.55,
    0.55,
    0.6
  ],
  "all_convictions": [
    0.15,
    0.2,
    0.2,
    0.2,
    0.25,
    0.25,
    0.25,
    0.3,
    0.3,
    0.35,
    0.35,
    0.4,
    0.4,
    0.4,
    0.45,
    0.55,
    0.55,
    0.6
  ],
  "rule": "median of non-FLAT convictions rounded up to 0.05; >= 8 needed",
  "median_nonflat": 0.4,
  "threshold": 0.4,
  "nonflat_opening_at_threshold": 7,
  "nonflat_at_or_above_reference_0_55": 3,
  "theses_at_cap": 0,
  "theses_above_cap": 0,
  "nonflat_at_cap": 0,
  "min_abs_balance_for_threshold": 0.0833,
  "analyst_statuses": {
    "fundamental_analyst": {
      "ok": 18
    },
    "technical_analyst": {
      "ok": 17,
      "low_quality": 1
    },
    "news_analyst": {
      "ok": 16,
      "low_quality": 2
    },
    "sentiment_analyst": {
      "ok": 17,
      "low_quality": 1
    },
    "quant_analyst": {
      "ok": 18
    }
  },
  "cost_usd_this_run": 0.732554708,
  "cost_usd_per_name_this_run": [
    0.052325236,
    0.055298716,
    0.051370576,
    0.05146786,
    0.050227948,
    0.046703806,
    0.048851884,
    0.057206854,
    0.047120122,
    0.058496398,
    0.048137464,
    0.054311206,
    0.052396102,
    0.058640536
  ],
  "seconds_per_name_this_run": [
    158.9,
    160.6,
    130.2,
    142.0,
    124.3,
    124.2,
    117.4,
    164.0,
    119.6,
    135.0,
    112.0,
    134.0,
    126.7,
    151.9
  ],
  "integrity_errors": 0
}
```

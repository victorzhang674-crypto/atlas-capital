# Live sample 2026-11-24: 14 names run of 14 picked

| Symbol | Bucket (rank, score) | Direction | Conviction | p10 / p50 / p90 | Horizon | Balance | Low-quality inputs | Cost USD | Seconds |
|---|---|---|---|---|---|---|---|---|---|
| GD | middle (270, -0.13) | FLAT | 0.25 | -8% / +0% / +8% | 21 | -0.56 | - | 0.0468 | 119.7 |
| HAS | top (471, +1.79) | LONG | 0.45 | -8% / +3% / +16% | 30 | +0.33 | sentiment | 0.0456 | 87.2 |
| HBAN | middle (230, -0.21) | FLAT | 0.25 | -10% / +0% / +10% | 20 | +0.23 | - | 0.0520 | 116.3 |
| ILMN | top (479, +2.00) | LONG | 0.50 | -20% / +3% / +25% | 20 | +0.80 | - | 0.0499 | 109.5 |
| IR | bottom (37, -1.25) | LONG | 0.35 | -18% / +3% / +25% | 60 | +0.33 | - | 0.0460 | 92.0 |
| ITW | top (455, +1.45) | LONG | 0.45 | -6% / +1% / +7% | 63 | +0.78 | - | 0.0433 | 86.1 |
| KDP | bottom (13, -1.64) | LONG | 0.35 | -10% / +2% / +15% | 42 | +0.33 | - | 0.0499 | 107.2 |
| MRNA | bottom (29, -1.35) | SHORT | 0.55 | -55% / -10% / +30% | 63 | -0.78 | - | 0.0505 | 103.3 |
| NI | middle (254, -0.15) | LONG | 0.35 | -7% / +2% / +12% | 30 | +0.43 | - | 0.0458 | 85.8 |
| NVDA | top (487, +2.43) | FLAT | 0.25 | -35% / +0% / +30% | 21 | +0.23 | - | 0.0588 | 112.0 |
| PM | top (463, +1.67) | FLAT | 0.25 | -10% / +0% / +10% | 21 | -0.20 | fundamental | 0.0446 | 83.9 |
| Q | bottom (5, -1.96) | FLAT | 0.20 | -12% / +0% / +10% | 21 | +0.40 | technical | 0.0525 | 107.2 |
| RSG | middle (246, -0.16) | LONG | 0.35 | -14% / +1% / +16% | 63 | +0.75 | - | 0.0570 | 130.3 |
| WYNN | bottom (45, -1.16) | SHORT | 0.40 | -22% / -6% / +10% | 21 | -0.27 | sentiment | 0.0486 | 94.9 |

```json
{
  "day": "2026-11-24",
  "names_picked": 14,
  "names_run": 14,
  "theses": 14,
  "direction_mix": {
    "FLAT": 5,
    "LONG": 7,
    "SHORT": 2
  },
  "direction_by_bucket": {
    "bottom": {
      "LONG": 2,
      "SHORT": 2,
      "FLAT": 1
    },
    "middle": {
      "LONG": 2,
      "SHORT": 0,
      "FLAT": 2
    },
    "top": {
      "LONG": 3,
      "SHORT": 0,
      "FLAT": 2
    }
  },
  "convictions": [
    0.2,
    0.25,
    0.25,
    0.25,
    0.25,
    0.35,
    0.35,
    0.35,
    0.35,
    0.4,
    0.45,
    0.45,
    0.5,
    0.55
  ],
  "at_or_above_threshold": 1,
  "nonflat": 9,
  "nonflat_at_or_above_threshold": 1,
  "bands": [
    0.13,
    0.16,
    0.19,
    0.2,
    0.2,
    0.22,
    0.24,
    0.25,
    0.3,
    0.32,
    0.43,
    0.45,
    0.65,
    0.85
  ],
  "analyst_statuses": {
    "fundamental_analyst": {
      "ok": 13,
      "low_quality": 1
    },
    "technical_analyst": {
      "ok": 13,
      "low_quality": 1
    },
    "news_analyst": {
      "ok": 14
    },
    "sentiment_analyst": {
      "ok": 12,
      "low_quality": 2
    },
    "quant_analyst": {
      "ok": 14
    }
  },
  "analyst_low_quality_rate": {
    "fundamental_analyst": 0.07142857142857142,
    "technical_analyst": 0.07142857142857142,
    "news_analyst": 0.0,
    "sentiment_analyst": 0.14285714285714285,
    "quant_analyst": 0.0
  },
  "cost_usd_total": 0.691287433,
  "cost_usd_per_name": [
    0.046805320000000004,
    0.045571768,
    0.051989907999999994,
    0.049876630000000005,
    0.046026658,
    0.043267372,
    0.049949068,
    0.050472382,
    0.045764096000000004,
    0.058782841999999995,
    0.044639872,
    0.05249359,
    0.057013695999999996,
    0.048634231
  ],
  "seconds_per_name": [
    119.7,
    87.2,
    116.3,
    109.5,
    92.0,
    86.1,
    107.2,
    103.3,
    85.8,
    112.0,
    83.9,
    107.2,
    130.3,
    94.9
  ],
  "integrity_errors": 0
}
```

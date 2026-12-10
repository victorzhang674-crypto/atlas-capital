# Live sample 2026-11-24: 18 names run of 18 picked

| Symbol | Bucket (rank, score) | Direction | Conviction | p10 / p50 / p90 | Horizon | Balance | Low-quality inputs | Cost USD | Seconds |
|---|---|---|---|---|---|---|---|---|---|
| ADI | bottom (21, -1.47) | SHORT | 0.60 | -18% / -5% / +8% | 30 | -0.80 | - | 0.1024 | 176.4 |
| CL | top (495, +3.32) | FLAT | 0.25 | -12% / +0% / +12% | 63 | -0.20 | technical | 0.1062 | 160.4 |
| EVRG | middle (238, -0.19) | FLAT | 0.15 | -6% / +0% / +6% | 21 | +0.33 | - | 0.1072 | 225.1 |
| EXC | middle (262, -0.14) | LONG | 0.30 | -6% / +2% / +9% | 15 | +0.23 | - | 0.0993 | 185.3 |
| GD | middle (270, -0.13) | no_thesis | | | | | | 0.0024 | 8.3 |
| HAS | top (471, +1.79) | no_thesis | | | | | | 0.0000 | 7.2 |
| HBAN | middle (230, -0.21) | no_thesis | | | | | | 0.0000 | 6.8 |
| ILMN | top (479, +2.00) | no_thesis | | | | | | 0.0026 | 7.0 |
| IR | bottom (37, -1.25) | no_thesis | | | | | | 0.0000 | 6.0 |
| ITW | top (455, +1.45) | no_thesis | | | | | | 0.0000 | 5.8 |
| KDP | bottom (13, -1.64) | no_thesis | | | | | | 0.0000 | 7.3 |
| MRNA | bottom (29, -1.35) | no_thesis | | | | | | 0.0000 | 6.1 |
| NI | middle (254, -0.15) | no_thesis | | | | | | 0.0000 | 8.1 |
| NVDA | top (487, +2.43) | no_thesis | | | | | | 0.0000 | 7.0 |
| PM | top (463, +1.67) | no_thesis | | | | | | 0.0000 | 5.7 |
| Q | bottom (5, -1.96) | no_thesis | | | | | | 0.0000 | 6.0 |
| RSG | middle (246, -0.16) | no_thesis | | | | | | 0.0000 | 5.9 |
| WYNN | bottom (45, -1.16) | no_thesis | | | | | | 0.0000 | 6.3 |

```json
{
  "day": "2026-11-24",
  "names_picked": 18,
  "names_run": 18,
  "theses": 4,
  "direction_mix": {
    "SHORT": 1,
    "FLAT": 2,
    "LONG": 1
  },
  "direction_by_bucket": {
    "bottom": {
      "LONG": 0,
      "SHORT": 1,
      "FLAT": 0
    },
    "middle": {
      "LONG": 1,
      "SHORT": 0,
      "FLAT": 1
    },
    "top": {
      "LONG": 0,
      "SHORT": 0,
      "FLAT": 1
    }
  },
  "convictions": [
    0.15,
    0.25,
    0.3,
    0.6
  ],
  "at_or_above_threshold": 1,
  "nonflat": 2,
  "nonflat_at_or_above_threshold": 1,
  "bands": [
    0.12,
    0.15,
    0.24,
    0.26
  ],
  "analyst_statuses": {
    "fundamental_analyst": {
      "ok": 4,
      "failed": 14
    },
    "technical_analyst": {
      "ok": 3,
      "low_quality": 1,
      "failed": 14
    },
    "news_analyst": {
      "ok": 4,
      "failed": 14
    },
    "sentiment_analyst": {
      "ok": 4,
      "failed": 14
    },
    "quant_analyst": {
      "ok": 6,
      "failed": 12
    }
  },
  "analyst_low_quality_rate": {
    "fundamental_analyst": 0.0,
    "technical_analyst": 0.05555555555555555,
    "news_analyst": 0.0,
    "sentiment_analyst": 0.0,
    "quant_analyst": 0.0
  },
  "cost_usd_total": 0.42007974400000003,
  "cost_usd_per_name": [
    0.10238726399999999,
    0.106242276,
    0.10715566400000001,
    0.099285068,
    0.002433636,
    0.0,
    0.0,
    0.0025758359999999998,
    0.0,
    0.0,
    0.0,
    0.0,
    0.0,
    0.0,
    0.0,
    0.0,
    0.0,
    0.0
  ],
  "seconds_per_name": [
    176.4,
    160.4,
    225.1,
    185.3,
    8.3,
    7.2,
    6.8,
    7.0,
    6.0,
    5.8,
    7.3,
    6.1,
    8.1,
    7.0,
    5.7,
    6.0,
    5.9,
    6.3
  ],
  "integrity_errors": 0
}
```

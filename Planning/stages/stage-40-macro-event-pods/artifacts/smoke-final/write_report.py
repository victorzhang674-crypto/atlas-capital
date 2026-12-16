"""Stage 40 chat 12: report.txt of the smoke re-run, from summary.json (the same layout as ../smoke/report.txt,
which chat 5 wrote by hand). Usage: python3 write_report.py <dir>."""

import json
import sys
from pathlib import Path

d = Path(sys.argv[1])
s = json.loads((d / "summary.json").read_text())
out = [
    "Stage 40 Task 10: real-lake smoke run on the final source (fda5303; in-sample; lake read only; shipped settings). "
    + s["result"],
    "",
]
for day, m in s["macro"].items():
    out.append(
        f"Global Macro {day}: outlook low_quality={m['outlook_low_quality']} ({m['outlook_views']} asset views), "
        f"PM {m['pm_status']}, {len(m['views'])} views, exits {m['exits']}, hedges {m['hedges']}, "
        f"dropped against trend {m['against_trend']}, clips {m['clips']}, strong trends {len(m['strong_trends'])}/"
        f"{m['eligible']}, outlook {m['outlook_s']} s, total {m['total_s']} s; problems {m['problems']}"
    )
    out.append(f"  regime: {m['regime']}")
e = s["event"]["decision"]
out += [
    "",
    f"Event-Driven {e['day']}: PM {e['pm_status']}; triggers {e['triggers_s']} s, draft {e['draft_s']} s",
    f"  pre-event (light research): {e['pre_candidates']}; research failed: {e['research_failed']}; low-quality "
    "reports: " + str({k: v["low_quality"] for k, v in e["research"].items() if v["low_quality"]}),
    f"  post-event: {e['post_candidates']}",
    f"  opened: {e['opened']}; gross {e['gross']:.4f}",
    "  trades: "
    + "; ".join(f"{t['symbol']} {t['kind']} w={t['weight']:+.4f} exit_by {t['exit_by']}" for t in e["live"]),
    f"  problems {e['problems']}",
    "",
    "Follow-through (scripted PM: HOLD/SKIP, no model call):",
]
for f in s["event"]["follow"]:
    out.append(f"  {f['day']} {f['seconds']:6.1f} s closed {f['closed']} problems {f['problems']}")
out += [
    f"  unclosed after follow-through: {s['event']['unclosed']}",
    "",
    f"Cost USD {s['cost']['total_usd']:.4f}: {json.dumps(s['cost']['by_agent'])}",
    f"LLM cache entries exported: {s['cache_entries']} (llm_cache.jsonl.gz)",
]
(d / "report.txt").write_text("\n".join(out) + "\n")

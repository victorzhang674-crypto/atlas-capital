import cProfile, importlib.util, os, pstats, sys, time
from datetime import date
from pathlib import Path
spec = importlib.util.spec_from_file_location("smoke", "Planning/stages/stage-40-macro-event-pods/artifacts/smoke_run.py")
smoke = importlib.util.module_from_spec(spec); spec.loader.exec_module(smoke)
from atlas.agents.pods import EventDrivenPod, EventPM, PodContext
from atlas.core.storage import Lake
from atlas.data.view import DataView
from atlas.llm import FakeLLM, LLMGateway
cfg = smoke._config(cache={"mode": "off"})
lake = Lake(Path(cfg.data.lake_path))
for arg in sys.argv[1:]:
    day = date.fromisoformat(arg)
    pod = EventDrivenPod("event_driven", cfg.pods["event_driven"],
        EventPM(LLMGateway(FakeLLM({"event_driven_pm": smoke._hold_and_skip}), cfg), config=cfg),
        pead=cfg.quant.alpha.pead)
    prof = cProfile.Profile(); t0 = time.time(); prof.enable()
    view = DataView(lake, day, cfg); trig = pod.triggers(view)
    rep = pod.propose_report(PodContext(view, run_id="t"))
    prof.disable()
    print(day, "total", round(time.time() - t0, 1), rep.details["post_candidates"], flush=True)
    pstats.Stats(prof).sort_stats("cumulative").print_stats(18)

import sys, numpy as np, pandas as pd
sys.path.insert(0,"Planning/stages/stage-41-black-litterman/artifacts")
import smoke_run as s
from atlas.portfolio import market_weights
from pathlib import Path
from datetime import date
lake_path=Path("/Users/zzjsmacbookair/Projects/atlas-capital/data")
for day in s.DAYS:
    cfg=s.cfg_for(lake_path,"zero_alpha"); lake=s.Lake(lake_path); cal=s.TradingCalendar(config=cfg.calendar)
    model=s.RiskModelStore(lake,cfg).read_snapshot(day); view=s.DataView(lake,day,cfg); market=s.style_inputs(view)
    sysp,_=s.systematic_proposal(lake,cfg,day); macro=s.macro_proposal(day); fund=s.synthetic_fundamental(model,market,day)
    s_all=list(fund.views)+list(macro.views)+list(sysp.views)
    for label,props in (("fund only",[fund]),("sys only",[sysp]),("macro only",[macro]),("all",[fund,macro,sysp])):
        r=s.expected_returns(props,model,as_of=day,universe=list(model.symbols),market=market,config=cfg,calendar=cal)
        w=r.w_mkt if r.w_mkt is not None else market_weights(market,list(model.symbols),model.etfs)[0]
        stocks=[x for x in r.symbols if x not in set(model.etfs)]
        viewed={v.ticker for v in r.views}; nv=[x for x in stocks if x not in viewed]
        d=(r.mu_bl-r.prior)
        allv={v.ticker for v in s_all}
        nv=[x for x in stocks if x not in allv]
        print(day,label,"w'dmu=%.4f"%float(w.to_numpy()@d.to_numpy()),"noview mean=%.4f"%float(d[nv].mean()),"n_noview",len(nv))
    cap=(market.caps/market.classes.reindex(market.caps.index).fillna(1).clip(lower=1)).dropna()
    fnames=[v.ticker for v in fund.views]
    print(day,"fund names cap share of stock caps = %.3f"%float(cap.reindex(fnames).sum()/cap.sum()))

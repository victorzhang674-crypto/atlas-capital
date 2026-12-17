import sys, math
sys.path.insert(0, "tests/unit/portfolio")
import numpy as np, pandas as pd
from bl_world import AS_OF, SYMBOLS, ETFS, STOCKS, risk_model, style_inputs
from atlas.core.config import AtlasConfig, BlackLittermanConfig, PortfolioConfig
from atlas.core.calendar import TradingCalendar
from atlas.core.types import PodProposal, View
from atlas.agents.pods.base import proposal_id_for
from atlas.portfolio import expected_returns, bl_posterior
from atlas.portfolio.black_litterman import market_weights, market_betas

cal = TradingCalendar(config=AtlasConfig().calendar)
model, market = risk_model(), style_inputs()
def cfg(prior):
    return AtlasConfig(portfolio=PortfolioConfig(black_litterman=BlackLittermanConfig(prior=prior)))
def prop(pod, views):
    return PodProposal(id=proposal_id_for(pod, AS_OF), pod=pod, as_of=AS_OF, views=tuple(views), rationale="t")
def v(t, r, c, h=21): return View(ticker=t, exp_return=r, confidence=c, horizon_days=h)
sysv=[v(s,0.03*(1 if i%2 else -1),0.6) for i,s in enumerate(["XOM","CVX","JPM","GS","PFE","MRK","GOOG","GOOGL"])]
fund=[v(s,0.2,0.6,63) for s in ("COP","BAC","PFE")]
mac=[v("SPY",0.08,0.5),v("XOM",-0.03,0.4)]
for prior in ("zero_alpha","equilibrium"):
    res=expected_returns([prop("systematic",sysv),prop("fundamental_ls",fund),prop("global_macro",mac)],model,as_of=AS_OF,universe=SYMBOLS,market=market,config=cfg(prior),calendar=cal)
    w=res.w_mkt.to_numpy(); n=len(res.symbols)
    sigma=(res.sigma_bl-res.cov_mean).to_numpy()
    P=res.pick.to_numpy()
    # D10 algebra
    hedged=[j for j,x in enumerate(res.views) if x.basis.value in("total","sector_relative")]
    print(prior,"max |w'Sigma p|/w'Sigma w over hedged rows:",max(abs(w@sigma@P[j]) for j in hedged)/(w@sigma@w))
    if prior=="equilibrium": print("  max |p.pi_eq| hedged:",max(abs(P[j]@(res.prior.to_numpy()-res.tilt.to_numpy())) for j in hedged))
    # coupling formula: w'(mu_bl-pi) = tau * sum_j (w'Sigma p_j)(A+ s)_j
    tau=0.05
    s=np.array([x.q_effective for x in res.views])-P@res.prior.to_numpy()
    om=np.array([tau*(1-x.confidence)/x.confidence*(P[j]@sigma@P[j]) for j,x in enumerate(res.views)])
    A=P@(tau*sigma)@P.T+np.diag(om)
    rhs=tau*float((P@sigma@w)@np.linalg.solve(A,s))
    lhs=float(w@(res.mu_bl-res.prior).to_numpy())
    print("  w'dmu lhs",lhs,"formula",rhs,"diff",lhs-rhs)
    mac_rows=[j for j,x in enumerate(res.views) if x.pod=="global_macro"]
    nonmac=[j for j in range(len(res.views)) if j not in mac_rows]
    print("  stock rows w'Sigma p:",max(abs((P@sigma@w)[nonmac])), " macro rows:",(P@sigma@w)[mac_rows])
    # sum-to-mu contributions
    c=res.expected.source_contributions
    print("  max sum err:",max(abs(math.fsum(c[x].values())-res.expected.mu[x]) for x in res.symbols))
# R3 substitutes independently of tests
CORR=np.array([[1,.488,.478,.515,.439,.512,.491],[.488,1,.664,.655,.310,.608,.779],[.478,.664,1,.861,.355,.783,.668],[.515,.655,.861,1,.354,.777,.653],[.439,.310,.355,.354,1,.405,.306],[.512,.608,.783,.777,.405,1,.652],[.491,.779,.668,.653,.306,.652,1]])
VOL=np.array([.16,.203,.248,.271,.21,.2,.187]); W=np.array([.016,.022,.052,.055,.116,.124,.615])
S=CORR*np.outer(VOL,VOL); d=2.5; t=0.05
pi=d*S@W; print("pi %",np.round(pi*100,3),"printed 3.9 6.9 8.4 9.0 4.3 6.8 7.6")
Pm=np.array([[0,0,-.295,1,0,-.705,0],[0,1,0,0,0,0,-1]]); Q=np.array([.05,.03])
om=np.diag(np.diag(Pm@(t*S)@Pm.T))
mu=pi+t*S@Pm.T@np.linalg.solve(Pm@(t*S)@Pm.T+om,Q-Pm@pi)
M=t*S-t*S@Pm.T@np.linalg.solve(Pm@(t*S)@Pm.T+om,Pm@(t*S))
ws=np.linalg.solve(d*(S+M),mu); print("w* %",np.round(ws*100,2))
lam=np.linalg.lstsq(Pm.T,ws-W/(1+t),rcond=None)[0]; print("identity resid",np.abs(Pm.T@lam-(ws-W/(1+t))).max(),"lam",lam)
# precision form independent
prec=np.linalg.inv(t*S); Mi=np.linalg.inv(prec+Pm.T@np.linalg.inv(om)@Pm)
mu2=Mi@(prec@pi+Pm.T@np.linalg.inv(om)@Q); print("gain vs precision max diff",np.abs(mu-mu2).max())

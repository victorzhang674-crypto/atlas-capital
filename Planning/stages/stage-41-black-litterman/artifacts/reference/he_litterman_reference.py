"""Stage 41 Task 1: independent reference values for the He & Litterman (1999) example.

He, G. and Litterman, R. (1999), "The Intuition Behind Black-Litterman Model Portfolios",
Goldman Sachs Investment Management Research: seven equity markets, delta 2.5, tau 0.05,
two relative views (Germany vs the rest of Europe +5%, Canada vs the US +3%), Omega =
diag(P tau Sigma P').

Two implementations that share no code with `atlas.portfolio.black_litterman`:

1. mpmath at 50 significant digits, in the *precision* (Theil mixed-estimation) form
       mu = [(tau S)^-1 + P' O^-1 P]^-1 [(tau S)^-1 pi + P' O^-1 Q]
       M  = [(tau S)^-1 + P' O^-1 P]^-1
   (the code under test uses the *gain* form pi + tau S P' (P tau S P' + O)^-1 (Q - P pi));
2. PyPortfolioOpt's `BlackLittermanModel` (an external library).

Run (needs pypi.org and files.pythonhosted.org):
    uv run --no-project --python 3.12 --with mpmath==1.3.0 --with pyportfolioopt==1.5.6 \
        python he_litterman_reference.py > he_litterman_reference.json
"""

import json

import mpmath as mp
import numpy as np
import pandas as pd
from pypfopt.black_litterman import BlackLittermanModel

mp.mp.dps = 50

NAMES = ["AUS", "CAN", "FRA", "GER", "JAP", "UK", "USA"]
CORR = [
    ["1", "0.488", "0.478", "0.515", "0.439", "0.512", "0.491"],
    ["0.488", "1", "0.664", "0.655", "0.310", "0.608", "0.779"],
    ["0.478", "0.664", "1", "0.861", "0.355", "0.783", "0.668"],
    ["0.515", "0.655", "0.861", "1", "0.354", "0.777", "0.653"],
    ["0.439", "0.310", "0.355", "0.354", "1", "0.405", "0.306"],
    ["0.512", "0.608", "0.783", "0.777", "0.405", "1", "0.652"],
    ["0.491", "0.779", "0.668", "0.653", "0.306", "0.652", "1"],
]
VOL = ["0.160", "0.203", "0.248", "0.271", "0.210", "0.200", "0.187"]
W_MKT = ["0.016", "0.022", "0.052", "0.055", "0.116", "0.124", "0.615"]
DELTA, TAU = "2.5", "0.05"
P = [
    ["0", "0", "-0.295", "1", "0", "-0.705", "0"],
    ["0", "1", "0", "0", "0", "0", "-1"],
]
Q = ["0.05", "0.03"]


def mpm(rows: list[list[str]]) -> mp.matrix:
    return mp.matrix([[mp.mpf(x) for x in row] for row in rows])


def col(values: list[str]) -> mp.matrix:
    return mp.matrix([mp.mpf(x) for x in values])


def floats(m: mp.matrix) -> list:
    if m.cols == 1:
        return [float(m[i]) for i in range(m.rows)]
    return [[float(m[i, j]) for j in range(m.cols)] for i in range(m.rows)]


n = len(NAMES)
corr, vol, w = mpm(CORR), col(VOL), col(W_MKT)
sigma = mp.matrix(n, n)
for i in range(n):
    for j in range(n):
        sigma[i, j] = corr[i, j] * vol[i] * vol[j]
delta, tau = mp.mpf(DELTA), mp.mpf(TAU)
pi = delta * sigma * w
p, q = mpm(P), col(Q)
omega = mp.matrix(2, 2)
for k in range(2):
    omega[k, k] = (p[k, :] * (tau * sigma) * p[k, :].T)[0, 0]
prec_prior = (tau * sigma) ** -1
m = (prec_prior + p.T * omega**-1 * p) ** -1
mu = m * (prec_prior * pi + p.T * omega**-1 * q)
sigma_bl = sigma + m
w_star = (delta * sigma_bl) ** -1 * mu

# PyPortfolioOpt, from the same inputs in float64.
s_df = pd.DataFrame(floats(sigma), index=NAMES, columns=NAMES)
bl = BlackLittermanModel(
    s_df,
    pi=np.array(floats(pi)),
    P=np.array(floats(p)),
    Q=np.array(floats(q)),
    omega=np.array(floats(omega)),
    tau=float(tau),
)
pypfopt_mu = bl.bl_returns()
pypfopt_cov = bl.bl_cov()

out = {
    "source": "He & Litterman (1999) inputs; mpmath 50 digits (precision form) + PyPortfolioOpt",
    "names": NAMES,
    "delta": float(delta),
    "tau": float(tau),
    "sigma": floats(sigma),
    "w_mkt": floats(w),
    "pi": floats(pi),
    "P": floats(p),
    "Q": floats(q),
    "omega_diag": [float(omega[k, k]) for k in range(2)],
    "mu_bl": floats(mu),
    "posterior_cov_of_mean": floats(m),
    "sigma_bl": floats(sigma_bl),
    "w_star": floats(w_star),
    "pypfopt_mu_bl": [float(pypfopt_mu[name]) for name in NAMES],
    "pypfopt_sigma_bl": pypfopt_cov.loc[NAMES, NAMES].to_numpy().tolist(),
    "max_abs_diff_mu_mpmath_vs_pypfopt": float(
        np.max(np.abs(np.array(floats(mu)) - pypfopt_mu[NAMES].to_numpy()))
    ),
    "max_abs_diff_sigma_bl_mpmath_vs_pypfopt": float(
        np.max(np.abs(np.array(floats(sigma_bl)) - pypfopt_cov.loc[NAMES, NAMES].to_numpy()))
    ),
}
print(json.dumps(out, indent=2))

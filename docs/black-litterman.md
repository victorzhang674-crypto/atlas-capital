# Black-Litterman: from pod views to expected returns

Stage 41 (spec §1.3, §3 principles 1 and 6, §5 step 10, §10). The pods propose **views**
(`PodProposal.views`: a return, a confidence and a horizon per ticker). This stage blends them
with a prior into one **expected return per name** (`ExpectedReturns`), which the optimiser
(Stage 42) uses. Maths decides size; the LLMs only supply views (spec §3 principle 1). It lives
in `atlas.portfolio.views` (collecting) and `atlas.portfolio.black_litterman` (the maths and the
entry point). Paper trading only; nothing here sends an order. Plain-words readings of each
decision are below; the plan is `Planning/stages/stage-41-black-litterman/plan.md`.

## What it does

For each call: (1) collect the pods' views, drop the ones that cannot be used (with a reason);
(2) build the **prior** π; (3) place each view on the prior's basis (a row of the pick matrix
`P` and a return `Q`); (4) set each view's uncertainty Ω from its confidence (Idzorek); (5)
compute the posterior mean μ and its covariance; (6) clip |μ|; (7) split μ by source so that
"which pod drove each μ" is a number, not a story. It is deterministic: the same inputs give a
bit-identical output.

## The maths

He and Litterman (1999), gain form. The prior is μ ~ N(π, τΣ); the views are Pμ = Q + ε with
ε ~ N(0, Ω), Ω diagonal. With `A = PτΣPᵀ + Ω`:

- `G = τΣPᵀA⁺`, `μ_BL = π + G(Q − Pπ)`;
- `M = τΣ − GPτΣ` (the posterior covariance of the mean), `Σ_BL = Σ + M`.

`A⁺` is an eigen pseudo-inverse whose cut-off is absolute on the prior's scale (eigenvalues below
`1e-12 × λ_max(PτΣPᵀ)` count as zero). It equals the inverse for ordinary views, and gives the
limit of certain views that coincide (their average). A near-zero-confidence view can therefore
never erase a certain one. With no views, μ = π and `M = τΣ` (so `Σ_BL = (1 + τ)Σ`). The maths is
tested against He and Litterman's own example (the code matches an independent 50-digit
calculation to 1e-12); the paper's printed optimal-weights table could not be obtained, so those
weights are pinned as computed values, not printed ones.

## Units and return bases

- Everything inside is **annual and arithmetic**: fractions per year, Σ in (fraction per year)².
  Σ is the risk model's daily covariance times `quant.features.sessions_per_year` (252).
- A `View.exp_return` is annualised by compounding, `(1 + r)^(P/h) − 1` (the Stage 04 contract).
  It is converted to the arithmetic basis, `(P/h) × ((1 + q)^(h/P) − 1)`, so that ±r over the
  horizon gives ±(P/h)·r. The pods that build Q linearly differ from this by under 2% relative.
- What μ means: in `equilibrium` mode, the expected excess-of-cash return. In `zero_alpha` mode
  (the default), the excess return the views alone imply, on a prior of zero (plus the momentum
  tilt). A market or asset-class direction comes only through the Global Macro pod's
  excess-return views on ETFs.

## What the prior is

`portfolio.black_litterman.prior` is `zero_alpha` (π is the momentum tilt only, the default,
right for a market-neutral book) or `equilibrium` (π = δΣw_mkt plus the tilt).

- Equilibrium: `w_mkt` are market-cap weights of the universe's stocks, from **per-listing** caps
  (a company's cap divided by its number of listings, so GOOGL and GOOG weigh as one company; ETFs
  have no weight). δ = `market_sharpe` / σ_mkt, so the market premium is `market_sharpe × σ_mkt`.
  Names without a usable cap get weight 0 and are listed in `no_cap`.
- The **momentum tilt** is Grinold's `momentum_ic × σ_spec × z × sqrt(P/h)` with the risk model's
  momentum exposure `z` (stocks only; ETFs get 0), reused from `atlas.quant.alpha.calibration`.
  `momentum_ic = 0.01` at `momentum_horizon_days = 21` is "half a typical monthly literature IC",
  not tuned on any backtest (the project's own in-sample IC of `momentum_12_1` is negative; Stage
  54 calibrates). `momentum_ic = 0` turns it off. Its cross-sectional mean is not 0.

## View basis per pod

Every view stays a view on its own ticker, but each pod forecasts a different thing, so
`PodConfig.view_basis` says what the pod's return is a return *of*:

| `view_basis` | Pod | Row of `P` | Q placed |
|---|---|---|---|
| `total` | Fundamental L/S (thesis p50, a total return) | market-hedged: `e_i − β_i·w_mkt` | `Q − r_f − β_i × premium` |
| `excess` | Global Macro (trend Sharpe × vol, an excess return); the default | `e_i` | `Q` |
| `sector_relative` | Systematic (a Grinold residual against the sector mean) | market-hedged: `s_i − b_i·w_mkt`, with `s_i = e_i − mean of e_j over the name's sector` and `b_i = β_i − mean of β_j over the sector` | `Q` |

Why the hedged rows: a plain row for a long-biased set of total returns on a zero-alpha prior
makes the model forecast a market rally (every name without a view got +2% to +9% in review). The
hedged row has `w_mktᵀΣp = 0`, so a stock pick carries no market information: the market
portfolio's implied return does not move (tested to 1e-12). The same holds for the Systematic
pod's residual forecasts (decision D10, found on the real lake): the plain sector-relative row
has `w_mktᵀΣp = σ²_mkt × (β_i − mean β of the sector)`, which is not 0 when the name's beta
differs from its sector's, so a set of residual forecasts implied a market move of about −2% that
no pod proposed, and in the `equilibrium` prior the residual forecast fought the CAPM spread
between the name and its sector. The hedge `b_i·w_mkt` removes exactly that exposure
(`b_i = s_iᵀΣw_mkt / w_mktᵀΣw_mkt`), so `w_mktᵀΣp = 0` and `p·π_eq = 0`; the sector part `s_i`
still sums to 0 and Q is unchanged. `total` and `sector_relative` views therefore need the caps
(`DataError` without `market`, in either prior). The sector set is the universe's non-ETF names
with the same sector exposure, found by factor name, so it depends on the `universe` passed. A
Global Macro view on SPY (`excess`, the plain row) reaches every stock through Σ (β × the view):
that is the intended channel for a market view, bounded later by Stage 42's beta band and Stage
43's hedge.

## Confidence, trust and the cap

- Idzorek: `ω_k = τ(1 − c_k)/c_k × p_kΣp_kᵀ`. For one view in isolation the posterior moves
  exactly the fraction c of the way from the prior to the 100% posterior; with several views this
  is approximate (He and Litterman's two views at c = 0.5 move 53.2% and 51.9%). τ cancels out
  of μ under this Ω (it still scales M).
- **Trust** is a pod-level multiplier (`trust={pod id: t}`, missing pods get `default_trust`,
  1.0 until Stage 54): the effective confidence is `min(max_confidence, t × c)`. The keys must
  name configured pods (an agent-keyed map is refused). Agent trusts already inside a pod's
  confidence (the Director's, the PM's) are **not** applied again.
- `max_confidence` (0.95) means no pod can express certainty: a confidence of 1 means "at least
  full". The 100%-confidence property (the posterior equals the view) is a property of
  `idzorek_omega` and `bl_posterior`, tested at the maths level; end to end a pod view moves at
  most `max_confidence` of the way. Below `min_confidence` a view is dropped.

## Guardrails

- **Q clip:** each view's annual return is limited to ±`max_abs_mu` (0.50) before anything else
  (a 5-session +5% thesis would otherwise be about +1,000%/yr). **Output clip:** μ is limited to
  ±`max_abs_mu`; the clipped names are listed and get a `clip` contribution.
- **Short-horizon shrink:** a view shorter than `short_horizon_days` (5) sessions is pulled toward
  the prior's value of the same portfolio by `min(1, h/short)`. It is inert for today's pods (the
  mandate lifts every horizon to 21) and is tested at the collection level.
- **Point in time:** a proposal after `as_of` and a model or caps dated on or after `as_of` raise
  `LookAheadError`; a model older than `max_model_age_sessions` is a `DataError`; a view is dropped
  as `expired` once the sessions since the proposal reach its horizon, and as `stale` beyond
  `max_proposal_age_sessions`. ETF exposures added to a model with `extend_model` must come from a
  view at or before the model's date.
- **Spillover:** every universe name gets a μ, including names without a view (through Σ).
  Which names to trade is Stage 42's job (`views_by_pod`). Universe names the model does not
  cover are listed in `uncovered`; a view outside the universe is dropped (`not_in_universe`).

## Correlated views

Ω is diagonal, so many views from one pod count as independent evidence: thirteen bullish
equity-ETF views at c = 0.5 act like a market view at c ≈ 0.93. The Idzorek map also ignores the
correlation between views. Stage 54 calibrates per-pod error correlation into Ω.

## Cross-pod coupling

Hedged rows make each stock view market-neutral on its own (`w_mktᵀΣp = 0`), but the posterior is
one joint calculation, so views from different pods are reconciled with each other. With the
stock pods alone the market portfolio's implied return does not move at all (at most 1e-16 on the
real lake: about 1e-17 on 2021-06-07, up to 1.0e-16 on 2020-03-23, both priors; corrected
2026-12-17, audit finding 4). Add the Global Macro pod's **absolute** ETF views and it can
move, because BL blends the two kinds of view: a relative view such as "energy names will lag the
market" together with an absolute one such as "XLE returns x" implies something about the market
itself, and the model passes part of that on. In the formulas, a stock view's share of the market
move is τ·Σ over macro rows j of `(w_mktᵀΣp_j) × (A⁺ s)_j`: it exists only through the macro rows,
and it depends on them being present, not on the macro pod's Q (so it is the same in both prior
modes). On the real lake, 2021-06-07: the macro views alone move the market +2.10% (zero_alpha),
all pods together +5.79%, so +3.69 points come from the stock views' coupling with the macro rows
(the stock pods' own entries in `source_contributions` then carry +3.55% of market move). On
2020-03-23 the coupling was +0.4 points.

Consequences:

- A pod's entry in `source_contributions` is its share of the **joint** posterior, including the
  coupling with the other pods. It is not the posterior that pod would give alone.
- Stage 42 bounds the market component with the beta band and decides whether per-pod sizing uses
  the joint entries or pod-alone posteriors (calling `expected_returns` with that pod's proposal
  only).
- **Zero-sum offset (T1).** Hedged alphas have no net market effect, so a long-biased view set
  that covers 39% of the market cap forces the names without a view to lag, cap-weighted:
  the equal-weighted mean of those names was −2.1% (cap-weighted −0.3%) on 2021-06-07 with the
  Fundamental pod alone, and the viewed and unviewed parts of `w_mkt·Δμ` cancel exactly.
- **Spillover (S2).** A view on one name moves the others through the sector and style
  covariances. That spillover is not a market bet (`w_mktᵀΔμ = 0`) and is small (means under
  0.3%), but it can correlate with β across the unviewed names (+0.45 on 2020-03-23): hedged rows
  guarantee `w_mktᵀΣp = 0`, not zero correlation with β.

## Failing safe

A view that cannot be placed is dropped with a reason (`expired`, `stale`, `zero_confidence`,
`negligible_confidence`, `not_in_universe`, `no_sector`, `no_sector_peers`), never guessed.
With no usable view, μ = π and `prior_only` is True with a warning: **callers (Stages 42, 49, 55)
must treat `prior_only` as "no new risk" and keep the current book.** A pod whose views were all
dropped logs a warning with the reasons. Inconsistent inputs raise (unknown pod, bad trust, a
reserved pod name `prior`/`momentum`/`clip`, missing caps, look-ahead, an old model).

## How to call it

```python
from atlas.portfolio import expected_returns

result = expected_returns(
    proposals,  # at most one PodProposal per pod
    model,  # a RiskModel dated before the decision day
    as_of=decision_day,
    universe=tradable_names,  # the names that get a mu (required)
    market=style_inputs,  # per-listing caps (StyleInputs); needed for equilibrium / total / sector_relative
    trust={"global_macro": 1.0},  # pod id -> trust; missing pods get default_trust
)
mu = result.expected.mu  # {symbol: annual expected return}
why = result.expected.source_contributions  # {symbol: {source: contribution}}
sigma = result.sigma_bl  # Sigma + M, annual: the optimiser's covariance
if result.prior_only:  # no view was placed: keep the current book
    ...
```

What comes back:


`ExpectedReturns` (`atlas.core.types`) holds `as_of`, `mu` and `source_contributions`: per
symbol, `prior` (always present, 0.0 in `zero_alpha`), `momentum`, one entry per pod, and `clip`;
the sources add up to μ within 1e-9. A pod's entry is its share of the joint
posterior, including the coupling with the other pods (see Cross-pod coupling), so `prior +
momentum + its entry` is not what the pod's views would give alone. `BLResult` adds the covariance
(`sigma_bl`, `cov_mean`), `views`, `dropped`, `capped`, `clipped_views`, `views_by_pod`,
`horizon_days` (for Stage 43's hurdle), `prior_only` and `counts`.

## Left to later stages

- Stage 42: the optimiser and its covariance choice; `prior_only` handling; per-pod μ and
  `views_by_pod`; a views-only pod's `max_gross` binds at sizing (with Stage 43).
- Stage 43: the cost hurdle (`horizon_days`) and hedging.
- Stage 54: the pod-level trust definition (so forecasts are not scored twice), Ω from the thesis'
  p10–p90 band, correlated-view Ω, calibration of each pod's shrunk Q and of `excess` views in
  `equilibrium` mode, the momentum IC.
- Stage 55: the audit record of each day's μ, and passing the pre-mandate horizon to this step.

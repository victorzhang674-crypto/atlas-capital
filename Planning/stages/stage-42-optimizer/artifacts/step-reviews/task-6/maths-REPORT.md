# maths review of solve_mvo (base 0d7a4f3)
Derivation: KKT.md. Certificate: lib.py `gap` (weak-duality upper bound by a HiGHS LP, own arithmetic; proves book and lambda together).

## Findings
M1 (major) OSQP fallback fails at its first solve (lambda = 0) at realistic size. optimizer.py:384.
  osqp_many.txt (vol cap binding, costs, eps=1e-6, K=10): user_limit at lambda=0 in 0/20 (n=10), 0/20 (20), 7/20 (50), 20/20 (100), 10/10 (200).
  osqp_time_500.txt: 8/8 cases fail at n=500, 11-17 s each. rand_OSQP.txt: 42 of 177 cap-form problems fail (n 1-60), 0 of 73 penalty form.
  For lambda >= 1 the same QPs take 50-2000 iterations. Prototype copy2 (no lambda=0 probe; start at 1; slack accepted when lambda(cap_used^2-sigma^2)<=1e-8):
  90/90 solved, n=500 binding cases 0.3-0.6 s (osqp_many2.txt, osqp_time2_500.txt). The slack n=500 case still fails in the prototype (needs a looser certified gap).
  The code follows plan decision 8 ("First lambda = 0"); the decision is what needs changing. Fail-safe today: solver_failed, no wrong book.
M2 (minor) No test pins the alignment of mu/costs with the free names after a pin. mutate.txt: `mu_all[:keep.sum()]` and `costs_all[:keep.sum()]` survive. Code is right (random runs with pins: gap ~0).
M3 (minor) No test fixes the size of the borrow charge in the solve: 2 x borrow survives.
M4 (minor) Clarabel at 1e-10 is `optimal_inaccurate` in 9/700 (snap_real), 1/120 (scale_real), 4/150 (dead) realistic solves, all n 300-500 in the first; SCS answered every one. The nine: all `optimal` at 1e-9 with objective within 1e-9 of SCS (clar.txt). With M1, SCS is the only real backup. SCS alone: 120/120 optimal, max 0.09 s.
M5 (nit) lambda_eff reported 0 though the cap binds when cap <= 1e-3 and weights are near the snap size: 13/300 extreme problems (ext_lam.txt). None in 700 realistic (cap 1%-15%) or 500 with cap 0.1%-0.5%.

## Checked
- 400 random problems, CLARABEL: 400 optimal; own split-variable model (HiGHS QP for penalty, Clarabel 1e-11 for cap): |dobj| max 3.9e-10, sigma 1.1e-6, weights 1.6e-5; no breach. SCS 250/250: duality gap max 5.5e-10; lambda vs Clarabel within 5.3e-6 relative.
- OSQP when it solves: objective up to 0.58% below Clarabel's (relative), lambda within 3.8%, by design of vol_tolerance; penalty form gap <= 1.5e-8. Up to 15 solves; degenerate LP optimum solved in 32 (24 with the tie-break).
- closed.txt, 300 closed forms: Clarabel objective and sigma < 1e-9, lambda < 1e-8 rel, weights max 3.6e-6 (5 of 300 above 1e-6).
- Decision 13: sound. From mu'w >= f*-d and sigma<=v: ||e||_Sigma^2 <= 2 v d/kappa, so d=1e-9 confines weights to 2e-5..1.7e-4 by itself; the direct 1e-6 check then tightens it. 17 of 20 formula faults killed; survivors are M2 (2) and M3.
- Snap: objective loss max 3.3e-8 in 1200 books, never a breach; margin -1e-6 relative on sigma. Dead band exact except names within 3e-6 of the edge.
- Tie-break: two-name hand solution within 2e-5; n=30-300 equal alphas within 7e-4 of the unique optimum (inside (d')'s 1e-3).
- Determinism: bit-identical hashes in two processes with different hash seeds and thread counts, all three solvers (det.txt).
- 274 existing tests pass in the copy.

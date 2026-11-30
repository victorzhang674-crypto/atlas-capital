"""Stage 32 part 6: compare _band with its six surviving mutants (11, 14, 15, 25, 28, 29)."""
import math, random
from atlas.agents.research.sentiment import _band, SCORE_SLACK

def make(lo_mul=100, lo_div=100, lo_le=False, hi_mul=100, hi_div=100, hi_ge=False):
    from atlas.agents.research.sentiment import fmt_score
    def band_(b, band):
        def inside(c): return abs(c / 100 - b) <= band + SCORE_SLACK
        low = math.floor((b - band) * lo_mul)
        while ((low / lo_div <= b) if lo_le else (low / lo_div < b)) and not inside(low):
            low += 1
        high = math.ceil((b + band) * hi_mul)
        while ((high / hi_div >= b) if hi_ge else (high / hi_div > b)) and not inside(high):
            high -= 1
        return f"[{fmt_score(max(-1.0, low / 100))}, {fmt_score(min(1.0, high / 100))}]"
    return band_

muts = {"orig-copy": make(), "11": make(lo_mul=101), "14": make(lo_div=101), "15": make(lo_le=True),
        "25": make(hi_mul=101), "28": make(hi_div=101), "29": make(hi_ge=True)}
rng = random.Random(6)
bands = [0.01, 0.02, 0.05, 0.1, 0.3, 0.5, 1.0, 2.0] + [rng.uniform(0.01, 2.0) for _ in range(40)]
bases = [-1.0, 1.0, 0.0, 0.995, -0.995, 0.005, -0.005, 0.130000004, -0.130000004, -0.6954]
bases += [c / 100 for c in range(-100, 101)] + [rng.uniform(-1, 1) for _ in range(2000)]
n = 0; diffs = {k: 0 for k in muts}
for band in bands:
    cases = list(bases)
    for c in range(-100, 101):  # exact ties at band + SCORE_SLACK
        for side in (1, -1):
            b = math.nextafter(c / 100 - side * (band + SCORE_SLACK), -math.inf)
            for _ in range(8):
                if -1 <= b <= 1 and abs(c / 100 - b) == band + SCORE_SLACK: cases.append(b)
                b = math.nextafter(b, math.inf)
    for b in cases:
        ref = _band(b, band); n += 1
        for k, f in muts.items():
            if f(b, band) != ref: diffs[k] += 1
print(f"{n} (baseline, band) cases; differences from _band:", diffs)

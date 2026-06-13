"""Tuning harness: every instrument family solo at 1 event/s.

Denser than the battery's bar pattern (sustained families play 1 note per
2 s there); this is the regime ADR 0006 left unconsolidated. Target per
family: >=95% on-channel (detection rate for percussive, coverage for
sustained), <=10% false lighting, and no persistent multi-row lighting.

Run:  .venv/bin/python -m aurora_web.tests.solo_1hz_tune [seed ...]
"""

import sys

import numpy as np

from aurora_web.tests.instrument_events import FAMILIES, SR, SUSTAINED
from aurora_web.tests.test_instrument_battery import (SKIP, false_rate,
                                                      render, score_family)

DUR = 45.0
PERIOD = 1.0


def build_1hz(rng, fam):
    n = int(DUR * SR)
    sig = np.zeros(n)
    gens = FAMILIES[fam]
    times = []
    t = 1.0
    while t < DUR - 1.5:
        te = t + rng.uniform(-0.008, 0.008)
        ev = gens[int(rng.integers(len(gens)))](rng)
        i0 = int(te * SR)
        seg = sig[i0:i0 + len(ev)]
        seg += ev[:len(seg)]
        times.append(te)
        t += PERIOD
    sig += rng.standard_normal(n) * 0.004
    peak = np.abs(sig).max()
    return (sig / max(peak, 1e-9) * 0.8).astype(np.float32), times


def trial(fam, seed):
    rng = np.random.default_rng(seed)
    sig, events = build_1hz(rng, fam)
    times, lit = render(sig)
    ev = [e for e in events if e > SKIP]
    guard = 1.2 if fam in SUSTAINED else (1.0 if fam in ("guitar", "bass") else 0.7)
    cov = [score_family(times, lit, fam, events, r) for r in range(5)]
    best = int(np.argmax(cov))
    fr = false_rate(times, lit, events, best, guard)
    in_win = np.zeros(len(times), dtype=bool)
    for e in ev:
        in_win |= (times >= e + 0.1) & (times <= e + 0.5)
    n_lit = lit[in_win].sum(axis=1)
    multi = float((n_lit >= 2).mean())
    return cov[best], fr, multi


def main(seeds=(11, 22, 33)):
    fails = 0
    for fam in FAMILIES:
        for seed in seeds:
            rate, fr, multi = trial(fam, seed)
            ok = rate >= 0.95 and fr <= 0.10 and multi <= 0.10
            fails += not ok
            print(f"{fam:8s} seed={seed:3d} rate={rate:.2f} fr={fr:.2f} "
                  f"multi2+={multi:.2f} {'PASS' if ok else 'FAIL'}", flush=True)
    print("OVERALL:", "PASS" if fails == 0 else f"FAIL ({fails})")
    return fails


if __name__ == "__main__":
    seeds = tuple(int(a) for a in sys.argv[1:]) or (11, 22, 33)
    sys.exit(1 if main(seeds) else 0)

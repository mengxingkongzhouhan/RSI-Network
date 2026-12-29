"""Two-choice flow placement on the eight L1 switches, before ns-3 replay."""

import random
import shutil
from collections import Counter
from functools import lru_cache

from network_rsi.algorithms import policy
from network_rsi.core import InvalidCandidate, read
from network_rsi.scenarios import moe
from network_rsi.scenarios.topology import GROUP, L1, RATE

CAP = RATE / 1e6  # original weight_a interface uses Mbps and microseconds
FRAME_BITS = 8 * (moe.ACTIVATION + 2)
WINDOW_US = 2.0


def place(tree, case, flows):
    """Only see reservations already made for this dispatch, never ns-3 outcomes."""
    rng = random.Random(case["seed"] ^ 0xBA1A)
    up, down = Counter(), Counter()
    selected = {}
    loads = [0] * L1
    changed = 0
    propagation = 2 * case["propagation_ns"] / 1000

    @lru_cache(maxsize=8192)
    def probability(a, b, n):
        try:
            return policy.evaluate_weight(
                tree,
                dict(
                    cap_a=CAP,
                    cap_b=CAP,
                    bg_a=min(CAP, a * FRAME_BITS / WINDOW_US),
                    bg_b=min(CAP, b * FRAME_BITS / WINDOW_US),
                    delay_a=propagation + a * FRAME_BITS / CAP,
                    delay_b=propagation + b * FRAME_BITS / CAP,
                    offered=n * FRAME_BITS / WINDOW_US,
                ),
            )
        except (ValueError, TypeError, ArithmeticError, RecursionError) as exc:
            raise InvalidCandidate(f"{case['name']}: {exc}") from exc

    for batch, phase, src, dst, via, n, _ in flows:
        if phase != "dispatch" or src // GROUP == dst // GROUP:
            continue
        # A is the original random L1. B and the draw are independent of the policy.
        other = (via + rng.randrange(1, L1)) % L1
        a = max(up[batch, src, via], down[batch, dst, via])
        b = max(up[batch, src, other], down[batch, dst, other])
        path = via if rng.random() < probability(a, b, n) else other
        selected[batch, src, dst] = path
        up[batch, src, path] += n
        down[batch, dst, path] += n
        loads[path] += n
        changed += path != via

    def routed():
        for batch, phase, src, dst, via, n, size in flows:
            if src // GROUP != dst // GROUP:
                key = (src, dst) if phase == "dispatch" else (dst, src)
                via = selected[(batch,) + key]
            yield batch, phase, src, dst, via, n, size

    return routed(), dict(
        dispatch_cross_flows=len(selected),
        rerouted=changed,
        l1_dispatch_packets=loads,
        peak_dispatch_link_packets=max(max(up.values(), default=0), max(down.values(), default=0)),
    )


def prepare(tree, path, output):
    target = output / "routed-inputs" / path.name
    target.mkdir(parents=True, exist_ok=True)
    for name in ("case.json", "routes.csv", "experts.csv"):
        shutil.copyfile(path / name, target / name)
    case = read(path / "case.json")
    rows, stats = place(tree, case, list(moe.read_csv(path / "flows.csv", moe.FLOWS)))
    moe.write_csv(target / "flows.csv", moe.FLOWS, rows)
    return target, stats

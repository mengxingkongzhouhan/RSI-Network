"""Runtime load-balancing transport. Only physical flow constraints live here."""

import random
from dataclasses import dataclass

from network_rsi.scenarios.topology import GROUP, L1


@dataclass(frozen=True)
class Router:
    binary: bytes
    iacc: tuple

    def replay(self, data, seed):
        from network_rsi.executors.guest import run_guest

        # Match the old trace's random stream exactly, independent of all decisions.
        rng = random.Random(seed ^ 0xBA1A)
        lines = iter(data.splitlines())
        batches, _ = map(int, next(lines).split())
        noise = []
        for _ in range(batches):
            _, n = map(int, next(lines).split())
            next(lines)
            for _ in range(n):
                src, dst, _, _ = map(int, next(lines).split())
                if src // GROUP != dst // GROUP:
                    noise.append(f"{rng.randrange(1, L1)} {int(rng.random() * (1 << 53))}\n")
        header = "0 0 0 " + " ".join(map(str, self.iacc)) + "\n"
        payload = header.encode() + data + "".join(noise).encode()
        return run_guest([["-2"]], moe_data=payload, controller=self.binary)[0]


def decode(flows, result):
    """Recover the exact forward/return choices recorded by the trusted simulator."""
    choices = result["routes"]
    indexes = {}
    loads = [[0] * L1 for _ in range(2)]
    changed = 0
    for b, phase, src, dst, via, n, _ in flows:
        if phase == "dispatch" and via >= 0:
            indexes[b, src, dst] = len(indexes) * 2
    if len(choices) != 2 * len(indexes) or any(k not in "01234567" for k in choices):
        raise ValueError("incomplete L1 decisions")
    actual = []
    for b, phase, src, dst, via, n, size in flows:
        if via >= 0:
            reverse = phase == "combine"
            i = indexes[(b, dst, src) if reverse else (b, src, dst)]
            via = int(choices[i + reverse])
            loads[reverse][via] += n
            changed += int(reverse and choices[i] != choices[i + 1])
        actual.append((b, phase, src, dst, via, n, size))
    return actual, dict(
        calls=result["route_calls"],
        pairs=len(indexes),
        asymmetric=changed,
        dispatch_packets=loads[0],
        combine_packets=loads[1],
    )

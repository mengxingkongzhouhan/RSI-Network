"""Run the ns-3-UB scenario through the single isolated guest backend."""
from network_rsi.core.paths import ROOT

LOCAL = ROOT / ".local"
VM = LOCAL / "guest"
PARAMETERS = ("cap_a", "cap_b", "delay_a", "delay_b", "bg_a", "bg_b",
              "offered", "flows", "queue")


def engine():
    """Return the only supported simulation backend: the ns3_ub guest."""
    return VM


def simulate_batch(jobs):
    args = [[str(c[k]) for k in PARAMETERS] + [str(seed), str(w)] for c,seed,w in jobs]
    return run_batch(args)


def replay_moe(data):
    """Pass a numeric workload file outside the shell argument list."""
    from network_rsi.executors.guest import run_guest

    return run_guest([["-2"]], moe_data=data)[0]


def run_batch(args):
    from network_rsi.executors.guest import run_guest

    return run_guest(args)

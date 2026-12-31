"""Dispatch the same ns-3-UB inputs to Linux processes or the Windows guest."""
import re
from network_rsi import native
from network_rsi.core.paths import ROOT

LOCAL = ROOT / ".local"
VM = LOCAL / "guest"
PARAMETERS = ("cap_a", "cap_b", "delay_a", "delay_b", "bg_a", "bg_b",
              "offered", "flows", "queue")


def engine():
    return native.WORK if native.ENABLED else VM


def validate_batch(batch, moe_data, controller):
    def valid(line):
        if line == ["-1"]:  # L0/L1 topology and port probes
            return True
        return len(line) == 11 and all(
            re.fullmatch(r"[0-9.+eE-]{1,32}", x) for x in line)

    if moe_data is not None:
        if batch != [["-2"]] or not re.fullmatch(rb"[0-9 \n]+", moe_data):
            raise ValueError("invalid MoE trace")
    elif not all(valid(line) for line in batch):
        raise ValueError("invalid simulator arguments")
    if controller is not None:
        if not moe_data or not moe_data.startswith(b"0 0 ") or not controller.startswith(b"\x7fELF"):
            raise ValueError("expected Linux controller and matching policy trace")


def simulate_batch(jobs):
    args = [[str(c[k]) for k in PARAMETERS] + [str(seed), str(w)] for c,seed,w in jobs]
    return run_batch(args)


def replay_moe(data, *, controller=None):
    return run_batch([["-2"]], moe_data=data, controller=controller)[0]


def run_batch(args, **options):
    if native.ENABLED:
        validate_batch(args, options.get("moe_data"), options.get("controller"))
        return native.run_native(args, **options)

    from network_rsi.executors.guest import run_guest

    return run_guest(args, **options)

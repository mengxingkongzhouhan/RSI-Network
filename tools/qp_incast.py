"""Optional positive control for the three congestion signals, separate from MoE."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from network_rsi.algorithms import RDMA_MODES
from network_rsi.core import save
from network_rsi.executors.qp_backend import check, image, run_case


def incast():
    # All senders are outside group 15. Fix L1=0 to induce a single bottleneck.
    return (
        "1 200\n0 96\n"
        + "0 " * 127
        + "1000\n"
        + "".join(f"{src} 127 0 64\n" for src in range(96))
    ).encode()


if __name__ == "__main__":
    output = Path(sys.argv[1])
    output.mkdir(parents=True, exist_ok=True)
    check()
    base = image()
    for name, mode in RDMA_MODES.items():
        row = run_case(base, mode, 301, incast())
        assert row["rx"] == row["sent"] == 2 * 96 * 64
        assert row["rdma"]["acks"] == row["rdma"]["data_packets"] == row["rx"] * 4
        save(output / (name + ".json"), row)
        print(name, row["batches"][0]["finish_ns"], row["rdma"], flush=True)

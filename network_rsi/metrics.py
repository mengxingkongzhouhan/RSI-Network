"""One equally weighted observation per (scenario, seed). Losses are fractions."""
from statistics import fmean


def metrics(r):
    counts = r["flow_rx"]
    sent, rx = r["sent"], r["rx"]
    bg_sent, bg_rx = r["background_sent"], r["background_rx"]
    if (sum(counts) != rx or not 0 < rx <= sent or not 0 <= bg_rx <= bg_sent
            or sent + bg_sent != rx + bg_rx + r["queue_drops"] or r["p99_ns"] <= 0):
        raise ValueError("ns-3 packet accounting error")
    delivery = rx / sent
    bg_retention = bg_rx / bg_sent if bg_sent else 1.0
    jain = rx ** 2 / (len(counts) * sum(x*x for x in counts))
    p99 = r["p99_ns"] / 1e6
    # Goodput normalized to actual bytes offered during the fixed sending window.
    score = .45 * delivery + .25 / (1 + p99) + .15 * jain + .15 * bg_retention
    return dict(combined_score=score, goodput_mbps=rx*r["packet_bytes"]*8000/r["window_ns"],
                p99_ms=p99, loss=1-delivery, fairness=jain, bg_loss=1-bg_retention)


def average(rows):
    return {k: fmean(row["metrics"][k] for row in rows) for k in rows[0]["metrics"]}

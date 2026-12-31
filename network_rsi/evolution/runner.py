"""Search on development data, freeze one plugin, then validate the pair."""

from hashlib import sha256

from network_rsi.algorithms.ub_cc import check_source
from network_rsi.core import SPLITS, save
from network_rsi.core.experiment import new_folder, prepare
from network_rsi.core.paths import ROOT
from network_rsi.core.specs import LB, source
from network_rsi.evolution.model import load_model
from network_rsi.evolution.search import adrs


def evolve(spec, *, model_config=None, output=ROOT / "runs"):
    if spec.search.iterations is None:
        raise ValueError("Evolution requires an explicit iteration count")
    initial = source(spec.initial, spec.task, spec.base)
    baseline = source(spec.baseline, spec.task, spec.base)
    for code in (initial, baseline):
        check_source(code, routing=spec.task == LB)
    endpoint = load_model(model_config)
    key = endpoint.credentials()
    folder = new_folder(output, spec.task)
    print(f"Evolution: {folder}", flush=True)
    sim = prepare(spec, folder)
    for name, code in (("initial", initial), ("baseline", baseline)):
        (folder / f"{name}.cc").write_text(code, encoding="utf8")

    reference = sim.build(baseline)
    dev = sim.execute(reference, "development", "baseline")
    sim.assess(dev, dev)
    save(folder / "reference.json", dev)
    best = adrs(sim, spec, initial, endpoint=endpoint, key=key)
    winner = best["source"]
    (folder / "frozen.cc").write_text(winner, encoding="utf8")

    validation = sim.execute(reference, "validation", "baseline")
    results = (
        validation
        if winner == baseline
        else sim.execute(sim.build(winner), "validation", "winner")
    )
    records = {
        "baseline": {"development": dev, "validation": validation},
        "winner": {"development": best["raw_observations"], "validation": results},
    }
    scores = {"measurements": {}}
    for split in SPLITS:
        scores[split] = {}
        scores["measurements"][split] = {}
        for label, parts in records.items():
            assessed = sim.assess(parts[split], records["baseline"][split])
            scores[split][label] = assessed["metrics"]
            scores["measurements"][split][label] = {
                r["name"]: r["measurements"] for r in assessed["observations"]
            }
    save(folder / "observations.json", records)
    save(
        folder / "programs.json",
        {
            name: sha256((folder / f"{name}.cc").read_bytes()).hexdigest()
            for name in ("baseline", "initial", "fixed", "frozen")
        },
    )
    save(folder / "scores.json", scores)
    return folder, scores

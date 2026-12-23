"""ADRS + ns-3 inner loop. Default is offline; only --live enables billing."""
import argparse
import asyncio
from contextlib import nullcontext
import csv
from datetime import datetime
import getpass
import json
import os
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parent
ADRS = Path(os.getenv("ADRS_HOME", str(ROOT.parent / "ADRS-main"))).resolve()
if (ADRS / "openevolve").is_dir():
    sys.path.insert(0, str(ADRS))
from network_rsi.evaluator import HERE, experiment
from network_rsi.feedback import install_feedback
from network_rsi.policy import MAX_CHARS
from network_rsi.report import save_report
from network_rsi.offline import local_api
from network_rsi.simulator import VM, engine
from network_rsi import iacc


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")


def summarize(folder, best, mode, rounds):
    trials = [json.loads(f.read_text(encoding="utf8")) for f in sorted((folder/"trials").glob("*.json"))]
    # The ADRS population may evict older trials. Count the run log instead.
    valid = [t for t in trials[1:] if t["metrics"].get("valid")]
    duplicates = sum("duplicate_of" in t for t in trials[1:])
    rejected = sum("rejection" in t and "duplicate_of" not in t for t in trials[1:])
    print(f"Unique valid: {len(valid)}, duplicates: {duplicates}, rejected: {rejected}", flush=True)
    if not trials or not trials[0]["metrics"].get("valid") or not valid:
        raise SystemExit(f"No valid child. See {folder} for logs and trial rejections.")
    if mode == "offline" and len(valid) != rounds:
        raise SystemExit(f"Expected {rounds} valid children, got {len(valid)}")
    print("Checking frozen winner on validation scenarios...", flush=True)
    comparison = {}
    for name, code in [("baseline",trials[0]["source"]), ("winner",best.code)]:
        comparison[name] = experiment(code, "validation")
    dump(folder/"validation.json", comparison)
    summary = dict(mode=mode, engine="ns-3.37 Linux guest" if engine()==VM else str(engine()),
                   rounds=rounds, evaluated_children=len(trials)-1, valid_children=len(valid),
                   duplicate_children=duplicates, rejected_children=rejected,
                   best_id=best.id, development={"baseline":trials[0]["metrics"],"winner":best.metrics},
                   validation={k:v["metrics"] for k,v in comparison.items()})
    dump(folder/"summary.json", summary)
    with (folder/"observations.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = None
        for label, item in [(f"dev-{i}",t) for i,t in enumerate(trials)] + list(comparison.items()):
            for row in item.get("observations",[]):
                flat = dict(stage=label,case=row["case"],seed=row["seed"],weight_a=row["weight_a"],
                            flows_a=row["raw"]["flows_a"],**row["metrics"])
                if writer is None:
                    writer = csv.DictWriter(f,fieldnames=list(flat))
                    writer.writeheader()
                writer.writerow(flat)
    for split in ("development","validation"):
        a,b = (summary[split][k] for k in ("baseline","winner"))
        print(f"{split}: score {a['combined_score']:.4f} -> {b['combined_score']:.4f}, "
              f"loss {a['loss']:.2%} -> {b['loss']:.2%}, "
              f"mean P99 {a['p99_ms']:.3f} -> {b['p99_ms']:.3f} ms")
    save_report(folder,summary,comparison,trials)
    print(f"Results: {folder / 'report.html'}")
    if len(valid) < rounds:
        print(f"Warning: {len(valid)}/{rounds} iterations produced a valid child. See logs.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live",action="store_true",help="use the official DeepSeek API (billable)")
    parser.add_argument("--iterations",type=int,default=None)
    parser.add_argument("--evaluate",type=Path,help="evaluate an arithmetic policy locally without ADRS")
    parser.add_argument("--iacc", nargs="?", type=Path, const=iacc.DEFAULT, metavar="SPEC",
                        help="compare IACC with equal sharing in ns-3 (optional JSON specification)")
    args = parser.parse_args()
    if args.iacc:
        if args.live or args.evaluate or args.iterations is not None:
            parser.error("--iacc is a standalone local benchmark")
        iacc.benchmark(args.iacc, ROOT / "runs" / datetime.now().strftime("%Y%m%d-%H%M%S-%f-iacc"))
        return
    if args.evaluate:
        print(json.dumps(experiment(args.evaluate.read_text(encoding="utf8"),"development"),indent=2))
        return
    rounds = args.iterations if args.iterations is not None else (1 if args.live else 3)
    if not 1 <= rounds <= (100 if args.live else 3):
        parser.error("offline: 1-3 iterations, live: 1-100")
    if not engine().exists():
        raise SystemExit("ns-3 not configured. See README.md")
    from openevolve import OpenEvolve
    from openevolve.config import LLMConfig, LLMModelConfig, load_config

    mode = "deepseek" if args.live else "offline"
    key = os.environ.pop("DEEPSEEK_API_KEY","") if args.live else "offline"
    if not key:
        key = getpass.getpass("DeepSeek API key (hidden, billable): ").strip()
    if not key:
        raise SystemExit("Missing API key")
    folder = ROOT / "runs" / (datetime.now().strftime("%Y%m%d-%H%M%S-%f")+"-"+mode)
    folder.mkdir(parents=True)
    os.environ["RSI_RUN"] = str(folder)
    os.environ["PYTHONUTF8"] = "1"
    for name in ("initial_program.py","scenarios.json","config.yaml"):
        shutil.copy2(HERE/name, folder/name)
    config = load_config(str(HERE/"config.yaml"))
    if config.evaluator.parallel_evaluations != 1:
        raise SystemExit("Sequential feedback and deduplication require parallel_evaluations: 1")
    if config.max_code_length != MAX_CHARS or config.diff_based_evolution:
        raise SystemExit(f"Expected full rewrites with max_code_length: {MAX_CHARS}")
    install_feedback()
    print(f"{mode}: {rounds} iterations, backend {engine()}",flush=True)
    with (nullcontext("https://api.deepseek.com") if args.live else local_api()) as url:
        params=config.llm
        config.llm=LLMConfig(models=[LLMModelConfig(name=params.models[0].name if args.live else "offline")],
                             api_base=url,api_key=key,retries=0,timeout=params.timeout,max_tokens=params.max_tokens)
        if args.live:
            config.random_seed=None
        evolution=OpenEvolve(str(HERE/"initial_program.py"), str(HERE/"evaluator.py"),
                             config=config,output_dir=str(folder))
        best=asyncio.run(evolution.run(iterations=rounds))
    if not best or not best.metrics.get("valid"):
        raise SystemExit(f"Evaluation failed. See {folder}")
    summarize(folder,best,mode,rounds)


if __name__ == "__main__":
    main()
elif __name__ == "__mp_main__" and os.getenv("RSI_RUN"):
    # Spawned workers import the launcher afresh on Windows.
    install_feedback()

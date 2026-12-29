"""Attach the most recent development rejection to the next ADRS request."""
import ast
import json
import os

from network_rsi.algorithms.policy import MAX_CHARS
from network_rsi.evolution.trials import record, trials_dir


def latest_feedback():
    folder = trials_dir()
    if folder and os.getenv("RSI_TASK") in ("moe", "whole", "fabric"):
        history = []
        for p in sorted(folder.glob("*.json"))[-12:]:
            t = json.loads(p.read_text(encoding="utf8"))
            if "rejection" in t:
                history.append("Rejected: " + t["rejection"][:600])
            else:
                params = list(t["parameters"].values()) if "parameters" in t else t["candidate"]
                values = [round(r["mean_ns"]/1000, 4) for r in t["observations"]]
                history.append(f"{params} -> {values} us, score {t['metrics']['combined_score']:.6f}")
                if "queue_ratio" in t["metrics"]:
                    for row in t["observations"]:
                        r = row["rdma"]
                        history.append(f"{row['name']} dispatch {row['dispatch_ns']} ns return {row['combine_ns']} ns "
                                       f"peak {r['peak_queue_bytes']} B, ECN {r['ecn']}, decreases {r['rate_decreases']}")
        return "Recent development results, in workload order:\n" + "\n".join(history)
    path = max(folder.glob("*.json"), default=None) if folder else None
    if not path:
        return ""
    trial = json.loads(path.read_text(encoding="utf8"))
    if "rejection" not in trial:
        return ""
    text = (f"Previous proposal {trial['candidate']} rejected before ns-3. "
            f"Reason: {trial['rejection'][:400]}\n"
            "Fix this issue even if the selected parent changed.")
    if "duplicate_of" in trial:
        # Only previously validated arithmetic, without comments.
        formula = ast.unparse(ast.parse(trial["source"]))
        text += "\nAvoid repeating this policy:\n" + formula[:1500]
    return text


def install_feedback():
    """This ADRS fork constructs its own OpenAILLM in each process."""
    from openevolve.llm import ensemble
    from openevolve.llm.openai import OpenAILLM
    from openevolve.utils.code_utils import parse_full_rewrite

    class FeedbackLLM(OpenAILLM):
        def __init__(self, model_cfg=None):
            super().__init__(model_cfg)
            if os.getenv("RSI_TASK") in ("moe", "whole", "fabric"):
                self.client.max_retries = 0

        async def generate_with_context(self, system_message, messages, **kwargs):
            # ADRS queues parent snapshots in advance. Read after the preceding
            # evaluation, at request time, independently of the sampled parent.
            folder = trials_dir()
            if folder and (folder.parent/"execution_error.json").exists():
                raise RuntimeError("aborting model requests after backend failure")
            feedback = latest_feedback()
            if feedback:
                last = messages[-1]
                messages = [*messages[:-1], {**last, "content": last["content"] + "\n\n" + feedback}]
            cached = folder.parent / "first_response.json" if folder else None
            if cached and cached.is_file() and not (folder.parent/"responses.jsonl").exists():
                prior = json.loads(cached.read_text(encoding="utf8"))
                if prior["model"] != self.model:
                    raise RuntimeError("incompatible cached model")
                response = prior["response"]
            else:
                response = await super().generate_with_context(system_message, messages, **kwargs)
            whole = os.getenv("RSI_TASK") == "whole"
            moe_mode = whole or os.getenv("RSI_TASK") == "moe"
            if moe_mode or os.getenv("RSI_TASK") in ("routing", "fabric"):
                with (trials_dir().parent / "responses.jsonl").open("a", encoding="utf8") as f:
                    f.write(json.dumps({"model": self.model, "response": response}) + "\n")
            # ADRS drops these two cases before calling evaluate().
            if os.getenv("RSI_DIFF") == "1":
                from openevolve.utils.code_utils import extract_diffs
                if not extract_diffs(response or ""):
                    record("", rejection="Expected SEARCH/REPLACE blocks")
                return response or ""
            if whole:
                from network_rsi.algorithms.cpp_controller import LIMIT
            limit = LIMIT if whole else MAX_CHARS
            code = parse_full_rewrite(response or "", "cpp" if whole else "python")
            if not code:
                name = "iacc_params" if moe_mode else "weight_a"
                record("", rejection="Empty reply. Return a cpp block defining Policy." if whole else
                       f"Empty reply. Return one Python code block defining {name}.")
            elif len(code) > limit:
                record(code, rejection=f"Policy has {len(code)} characters, limit {limit}. Shorten it.")
            return response or ""

    ensemble.OpenAILLM = FeedbackLLM

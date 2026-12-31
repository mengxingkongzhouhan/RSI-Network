"""Attach the most recent development rejection to the next ADRS request."""
import ast
import json
import os

from network_rsi.algorithms.policy import MAX_CHARS
from network_rsi.evolution.trials import record, trials_dir

CPP_TASKS = {"whole", "congestion_control", "load_balancing"}
HISTORY_TASKS = CPP_TASKS | {"fabric"}


def latest_feedback():
    folder = trials_dir()
    if folder and os.getenv("RSI_TASK") in HISTORY_TASKS:
        history = []
        for p in sorted(folder.glob("*.json"))[-12:]:
            t = json.loads(p.read_text(encoding="utf8"))
            if "rejection" in t:
                history.append("Rejected: " + t["rejection"][:600])
            else:
                candidate = t["candidate"]
                values = [round(r["mean_ns"]/1000, 4) for r in t["observations"]]
                history.append(f"{candidate} -> {values} us, score {t['metrics']['combined_score']:.6f}")
                for row in t["observations"]:
                    if "measurements" in row:
                        history.append(f"{row['name']} {row['measurements']}")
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
            if os.getenv("RSI_TASK") in HISTORY_TASKS:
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
            default_language = "cpp" if os.getenv("RSI_TASK") in CPP_TASKS else "python"
            language = os.getenv("RSI_LANGUAGE", default_language)
            if folder and os.getenv("RSI_TASK"):
                with (folder.parent / "responses.jsonl").open("a", encoding="utf8") as f:
                    f.write(json.dumps({"model": self.model, "response": response}) + "\n")
            # ADRS drops these two cases before calling evaluate().
            if os.getenv("RSI_DIFF") == "1":
                from openevolve.utils.code_utils import extract_diffs
                if not extract_diffs(response or ""):
                    record("", rejection="Expected SEARCH/REPLACE blocks")
                return response or ""
            limit = int(
                os.getenv("RSI_CODE_LIMIT", "32000" if language == "cpp" else str(MAX_CHARS))
            )
            code = parse_full_rewrite(response or "", "cpp" if language == "cpp" else "python")
            if not code:
                record("", rejection="Empty reply. Return a complete cpp block." if language == "cpp" else
                       "Empty reply. Return one Python code block defining weight_a.")
            elif len(code) > limit:
                record(code, rejection=f"Policy has {len(code)} characters, limit {limit}. Shorten it.")
            return response or ""

    ensemble.OpenAILLM = FeedbackLLM

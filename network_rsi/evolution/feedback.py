"""Attach the most recent development rejection to the next ADRS request."""

import json
import os

from network_rsi.evolution.trials import record, trials_dir


def latest_feedback():
    folder = trials_dir()
    if not folder:
        return ""
    history = []
    for path in sorted(folder.glob("*.json"))[-12:]:
        trial = json.loads(path.read_text(encoding="utf8"))
        if "rejection" in trial:
            history.append("Rejected: " + trial["rejection"][:600])
        else:
            history.append(
                f"{trial['candidate']} score {trial['metrics']['combined_score']:.6f}"
            )
            for row in trial["observations"]:
                history.append(f"{row['name']} {row['measurements']}")
    return "Recent development results:\n" + "\n".join(history) if history else ""


def install_feedback():
    """This ADRS fork constructs its own OpenAILLM in each process."""
    from openevolve.llm import ensemble
    from openevolve.llm.openai import OpenAILLM
    from openevolve.utils.code_utils import parse_full_rewrite

    class FeedbackLLM(OpenAILLM):
        def __init__(self, model_cfg=None):
            super().__init__(model_cfg)
            self.client.max_retries = 0

        async def generate_with_context(self, system_message, messages, **kwargs):
            # ADRS queues parent snapshots in advance. Read after the preceding
            # evaluation, at request time, independently of the sampled parent.
            folder = trials_dir()
            if folder and (folder.parent / "execution_error.json").exists():
                raise RuntimeError("aborting model requests after backend failure")
            feedback = latest_feedback()
            if feedback:
                last = messages[-1]
                messages = [
                    *messages[:-1],
                    {**last, "content": last["content"] + "\n\n" + feedback},
                ]
            response = await super().generate_with_context(
                system_message, messages, **kwargs
            )
            if folder:
                with (folder.parent / "responses.jsonl").open(
                    "a", encoding="utf8"
                ) as f:
                    f.write(
                        json.dumps({"model": self.model, "response": response}) + "\n"
                    )
            # ADRS drops these two cases before calling evaluate().
            if os.getenv("RSI_DIFF") == "1":
                from openevolve.utils.code_utils import extract_diffs

                if not extract_diffs(response or ""):
                    record("", rejection="Expected SEARCH/REPLACE blocks")
                return response or ""
            limit = int(os.environ["RSI_CODE_LIMIT"])
            code = parse_full_rewrite(response or "", "cpp")
            if not code:
                record("", rejection="Empty reply. Return a complete cpp block.")
            elif len(code) > limit:
                record(
                    code,
                    rejection=f"Policy has {len(code)} characters, limit {limit}. Shorten it.",
                )
            return response or ""

    ensemble.OpenAILLM = FeedbackLLM

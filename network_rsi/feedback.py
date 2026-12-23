"""Attach the most recent development rejection to the next ADRS request."""
import ast
import json

from network_rsi.evaluator import record, trials_dir
from network_rsi.policy import MAX_CHARS


def latest_feedback():
    folder = trials_dir()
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
        async def generate_with_context(self, system_message, messages, **kwargs):
            # ADRS queues parent snapshots in advance. Read after the preceding
            # evaluation, at request time, independently of the sampled parent.
            feedback = latest_feedback()
            if feedback:
                last = messages[-1]
                messages = [*messages[:-1], {**last, "content": last["content"] + "\n\n" + feedback}]
            response = await super().generate_with_context(system_message, messages, **kwargs)
            # ADRS drops these two cases before calling evaluate().
            code = parse_full_rewrite(response or "", "python")
            if not code:
                record("", rejection="Empty reply. Return one Python code block defining weight_a.")
            elif len(code) > MAX_CHARS:
                record(code, rejection=f"Policy has {len(code)} characters, limit {MAX_CHARS}. Shorten it.")
            return response or ""

    ensemble.OpenAILLM = FeedbackLLM

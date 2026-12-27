"""Stage 5: LLM writes the final policy, code validates it."""
import json

from .impact import check_policy
from .llm_client import RETRIES, LLMError, chat_json
from .schemas import Policy


def synthesize(s, clarifications: list[str], anchors):
    """Returns (policy or None, errors). None means Needs_Human_Review."""
    prompt = (f"Requirement: {s.original_text}\nUse only this vocabulary: "
              f"{s.vocabulary.model_dump_json()}\nClarifications: {json.dumps(clarifications)}\n"
              "Write the access-control policy. Semantics: default deny, deny overrides, "
              "require lists attributes that must be true.")
    errors = []
    for _ in range(RETRIES + 1):
        try:
            policy = chat_json(prompt + (f"\nFix these errors: {errors}" if errors else ""), Policy)
        except LLMError as e:
            return None, [str(e)]
        errors = check_policy(policy, anchors)
        if not errors:
            return policy, []
    return None, errors

"""Stages 1-2: draft a scenario for HUMAN REVIEW.
Usage: python -m clarifyguard.extract R002 healthcare "requirement text" """
import sys
from pathlib import Path

from .llm_client import chat_json
from .schemas import Scenario


def draft(rid: str, domain: str, text: str) -> Scenario:
    s = chat_json(
        f"requirement_id={rid}, domain={domain}\nRequirement: {text}\n"
        "Build the vocabulary (snake_case), a base_policy with neutral defaults, and "
        "at least 4 ambiguities, each with exactly two plausible boolean readings. "
        "policy_path must be $.rules[i].enabled or $.rules[i].require.<attribute> "
        "and must already exist in base_policy. Leave answers and generic_answers empty.",
        Scenario)
    s.reviewed = False
    s.answers = {}
    return s


if __name__ == "__main__":
    rid, domain, text = sys.argv[1:4]
    out = Path("data/scenarios") / f"{rid}.json"
    if out.exists():
        sys.exit(f"{out} exists; not overwriting")
    out.write_text(draft(rid, domain, text).model_dump_json(indent=2))
    print(f"Draft saved to {out}. Review it, add answers, set reviewed=true, "
          "and write the anchor and held-out files.")

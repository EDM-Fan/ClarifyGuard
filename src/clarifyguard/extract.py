"""Stages 1-2: draft a scenario for HUMAN REVIEW.
Usage: python -m clarifyguard.extract R002 healthcare "requirement text" """
import sys
from pathlib import Path

from .llm_client import chat_json
from .schemas import Scenario

# Prompt explanation included inline for clarity:
# domain parameter influences vocabulary (roles, actions, resources, attributes)
# and helps the LLM generate context-appropriate policy rules and questions.


def draft(rid: str, domain: str, text: str) -> Scenario:
    """Generate a draft scenario from a natural language requirement.

    The domain parameter provides context for generating appropriate vocabulary
    (roles, actions, resources, attributes) and policy rules.

    Rule.require semantics (from evaluator.py):
    - For DENY rules: require={'attr': True} means the deny rule APPLIES only when
      the request has attr=True. If attr is missing or False, the deny doesn't match.
    - For ALLOW rules: require={'attr': True} means the allow rule APPLIES only when
      the request has attr=True. Missing/False attributes cause the rule not to match.
    - An attribute not in require means it's not checked for that rule.
    - Default: if require is empty {}, the rule applies regardless of attributes.

    Example for "Do not allow sharing PDFs outside the company":
    - A deny rule with resource='pdf', roles=['*'], require={'outside_company': True}
      means: Deny sharing PDFs when outside_company attribute is True
    """
    s = chat_json(
        f"requirement_id={rid}, domain={domain}\nRequirement: {text}\n"
        "Build the vocabulary (snake_case, appropriate for the domain), a base_policy with neutral defaults, and "
        "at least 4 ambiguities, each with exactly two plausible boolean readings.\n"
        "policy_path must be $.rules[i].enabled or $.rules[i].require.<attribute> "
        "and must already exist in base_policy.\n"
        "For each ambiguity, provide answer_true and answer_false as plain English explanations "
        "of what each choice means in the context of the requirement.\n"
        "For example, if question='Are contractors considered outside the company?' and value=True,\n"
        "answer True='Yes, contractors are treated as outside the company and blocked from sharing.'\n"
        "answer False='No, contractors are treated as inside the company and can share.\"\n"
        "Leave answers and generic_answers empty.\n"
        "IMPORTANT: If the requirement says 'Do not allow X outside', create a DENY rule "
        "where the deny applies only when the 'outside' attribute is True.",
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
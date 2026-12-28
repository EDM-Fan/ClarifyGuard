"""Stages 1-2: draft a scenario for HUMAN REVIEW.
Usage: python -m clarifyguard.extract R002 healthcare "requirement text" """
import sys
from typing import Literal, List
from pathlib import Path

from pydantic import BaseModel, Field

from .llm_client import chat_json
from .schemas import Scenario, Vocabulary, Policy, Rule, Ambiguity


class DraftField(BaseModel):
    """One structured draft field from the LLM; rules are built deterministically in Python."""
    who: list[str] = Field(min_length=1, description="roles")
    action: str = Field(description="the action being controlled")
    file: str = Field(description="the resource being shared")
    block_or_allow: Literal["allow", "deny"] = Field(description="allow or deny")
    conditions: dict[str, bool] = Field(
        default_factory=dict,
        description="condition_name -> True if the rule applies when condition is met"
    )
    # location field is derived from conditions if present, else 'any'


class DraftAmbiguity(BaseModel):
    """One unclear point suggested by the LLM; validated by code before use."""
    field: str = Field(description="short name for the ambiguity, matches a condition name")
    policy_path: str = Field(description="$.rules[i].enabled or $.rules[i].require.<condition>")
    question: str = Field(description="plain English question about what is unclear")
    answer_true: str = Field(description="plain English meaning of value=True")
    answer_false: str = Field(description="plain English meaning of value=False")


class DraftScenario(BaseModel):
    """Wrapper for draft fields and ambiguities from the LLM."""
    fields: List[DraftField]
    ambiguities: List[DraftAmbiguity]
    unsupported_reason: str | None = Field(None, description="Why sentence cannot be represented")


def draft(rid: str, domain: str, text: str) -> Scenario:
    """Generate a draft scenario from a natural language requirement.

    The LLM returns structured fields plus ambiguous points. Rules are built
    deterministically in Python. Each ambiguity is validated: set_field must
    change exactly one field, otherwise the ambiguity is dropped.

    If the sentence cannot be represented in the rule format, sets unsupported_reason.
    """
    # Import here to avoid circular imports
    from .clarify import set_field
    from .impact import generate_probes
    from .evaluator import evaluate

    s = chat_json(
        f"requirement_id={rid}, domain={domain}\nRequirement: {text}\n"
        "Return a JSON object with keys 'fields' and 'ambiguities'.\n"
        "fields: array of draft field objects, one per rule.\n"
        "  Each field has: who (list of roles), action, file, block_or_allow ('allow'|'deny'),\n"
        "  conditions (dict mapping condition_name to True if rule applies when condition holds).\n"
        "  Examples of conditions: approval (need approval?), time (only at certain hours?),\n"
        "  location (inside vs outside?), confidentiality (sensitive data?), etc.\n"
        "ambiguities: array of ambiguous point objects.\n"
        "  Each has: field (condition name), policy_path ('$.rules[i].enabled' or '$.rules[i].require.<condition>'),\n"
        "  question (plain English), answer_true, answer_false.\n"
        "unsupported_reason: if the requirement can't be modeled, describe why (null if representable).\n"
        "Examples (NOT from the test sentences):\n"
        "Example 1: 'Do not allow sharing resumes outside business hours.'\n"
        "  conditions: {'time': True} means only applies during business hours.\n"
        "Example 2: 'Do not allow sharing confidential documents without approval.'\n"
        "  conditions: {'approval': False} means require approval (deny if not approved).\n"
        "Return only the JSON object.",
        DraftScenario)

    # Check if sentence is unsupported
    if s.unsupported_reason:
        # Return a minimal scenario with no rules, just the unsupported flag
        vocabulary = Vocabulary(
            roles=["employee"],
            actions=["share"],
            resources=["file"],
            attributes=[],
        )
        return Scenario(
            requirement_id=rid,
            domain=domain,
            original_text=text,
            vocabulary=vocabulary,
            base_policy=Policy(rules=[]),
            ambiguities=[],
            unsupported_reason=s.unsupported_reason,
            reviewed=False,
            answers={},
        )

    fields = s.fields

    # Build vocabulary from structured fields - collect ALL conditions from all fields
    all_roles = sorted({r for f in fields for r in f.who})
    all_actions = sorted({f.action for f in fields})
    all_resources = sorted({f.file for f in fields})
    all_conditions = sorted({c for f in fields for c in f.conditions.keys()})

    vocabulary = Vocabulary(
        roles=all_roles or ["employee"],
        actions=all_actions or ["share"],
        resources=all_resources or ["file"],
        attributes=all_conditions,  # Dynamic attributes from the sentence
    )

    # Build Policy rules deterministically from structured fields
    rules = []
    for i, f in enumerate(fields):
        require = dict(f.conditions) if f.conditions else {}
        rules.append(Rule(
            id=f"rule_{i}",
            effect=f.block_or_allow,
            roles=f.who,
            actions=[f.action],
            resource=f.file,
            require=require,
            enabled=True,
        ))
    # Ensure we have matching allow rules for deny rules on the same resource/action
    for r in list(rules):
        if r.effect == "deny" and r.require:
            # Check if there's an allow rule for the same resource and action
            if not any(a.effect == "allow" and a.resource == r.resource and a.actions == r.actions
                       for a in rules):
                rules.append(Rule(id=f"rule_{len(rules)}", effect="allow", roles=r.roles,
                                  actions=r.actions, resource=r.resource, require={}, enabled=True))

    base_policy = Policy(rules=rules)

    # Generate probe requests - build from the sentence's own vocabulary
    probes = list(generate_probes(vocabulary))

    # Validate ambiguities: each policy_path must change exactly one field via set_field,
    # AND must change the policy in a way that affects probe evaluations.
    # Drop ambiguities whose path doesn't exist, doesn't change policy, or has no impact on any probe.
    validated_ambiguities = []
    amb_idx = 1
    for da in s.ambiguities:
        try:
            p1 = set_field(base_policy, da.policy_path, True)
            p2 = set_field(base_policy, da.policy_path, False)
        except (ValueError, IndexError):
            continue  # path not supported by set_field — drop this ambiguity
        # Check that True vs False actually differ
        if p1.model_dump() == p2.model_dump():
            continue  # no change — drop this ambiguity
        # Check that the ambiguity affects at least one probe (different results on Try vs No)
        affects_probe = False
        for probe in probes:
            result1 = evaluate(base_policy, probe)
            result2 = evaluate(p1, probe)
            result3 = evaluate(p2, probe)
            if result2 != result3:
                affects_probe = True
                break
        if not affects_probe:
            continue  # no impact on any probe — drop this ambiguity
        validated_ambiguities.append(Ambiguity(
            ambiguity_id=f"A{amb_idx}",
            field=da.field,
            policy_path=da.policy_path,
            possible_values=[True, False],
            question=da.question,
            answer_true=da.answer_true,
            answer_false=da.answer_false,
        ))
        amb_idx += 1

    scenario = Scenario(
        requirement_id=rid,
        domain=domain,
        original_text=text,
        vocabulary=vocabulary,
        base_policy=base_policy,
        ambiguities=validated_ambiguities,
        unsupported_reason=None,
        reviewed=False,
        answers={},
    )
    scenario.reviewed = False
    scenario.answers = {}
    return scenario


if __name__ == "__main__":
    rid, domain, text = sys.argv[1:4]
    out = Path("data/scenarios") / f"{rid}.json"
    if out.exists():
        sys.exit(f"{out} exists; not overwriting")
    out.write_text(draft(rid, domain, text).model_dump_json(indent=2))
    print(f"Draft saved to {out}. Review it, add answers, set reviewed=true, "
          "and write the anchor and held-out files.")
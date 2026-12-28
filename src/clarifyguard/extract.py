"""Stages 1-2: draft a scenario for HUMAN REVIEW.
Usage: python -m clarifyguard.extract R002 healthcare "requirement text" """
import sys
from typing import Literal, List
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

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
        description="condition_name -> true; every condition name is a positive assertion"
    )

    @field_validator("conditions")
    @classmethod
    def conditions_must_be_true(cls, value: dict[str, bool]) -> dict[str, bool]:
        false_conditions = [name for name, holds in value.items() if holds is not True]
        if false_conditions:
            raise ValueError(
                "conditions must map positive condition names to true "
                "(e.g. use not_approved: true, not approval: false): "
                + ", ".join(false_conditions)
            )
        return value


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
    other_roles: List[str] = Field(
        default_factory=list,
        description="plausible roles not mentioned in any field, for requests outside the rules",
    )
    other_actions: List[str] = Field(
        default_factory=list,
        description="plausible actions not mentioned in any field, for requests outside the rules",
    )
    other_resources: List[str] = Field(
        default_factory=list,
        description="plausible resources not mentioned in any field, for requests outside the rules",
    )


def _string_list(value) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if isinstance(item, str) and item.strip()]


def _dedupe(values: list[str]) -> list[str]:
    seen = set()
    result = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _fallback_variant(values: list[str]) -> list[str]:
    """Derive one extra value from the sentence's own vocabulary (no fixed word lists)."""
    if not values:
        return []
    used = set(values)
    base = values[0]
    candidate = f"other {base}"
    suffix = 2
    while candidate in used:
        candidate = f"other {base} {suffix}"
        suffix += 1
    return [candidate]


def _extras(raw_values, base_values: list[str]) -> list[str]:
    raw = _string_list(raw_values)
    extras = [value for value in raw if value not in base_values]
    extras = _dedupe(extras)
    if not extras:
        extras = _fallback_variant(base_values)
    return extras


def draft(rid: str, domain: str, text: str) -> Scenario:
    """Generate a draft scenario from a natural language requirement.

    The LLM returns structured fields plus ambiguous points. Rules are built
    deterministically in Python. Each ambiguity is validated: set_field must
    change exactly one field, otherwise the ambiguity is dropped.

    If the sentence cannot be represented in the rule format, sets unsupported_reason.
    """
    from .clarify import set_field
    from .impact import generate_probes, PATH
    from .evaluator import evaluate

    s = chat_json(
        f"requirement_id={rid}, domain={domain}\nRequirement: {text}\n"
        "Return one JSON object with keys 'fields', 'ambiguities', 'other_roles', "
        "'other_actions', 'other_resources', 'unsupported_reason'.\n"
        "fields: array of draft field objects, one per rule.\n"
        "  Each field has: who (list of roles), action, file, block_or_allow "
        "('allow'|'deny'), conditions (dict mapping condition_name to true).\n"
        "  Only include conditions the sentence requires. A condition name must be a "
        "positive statement that is true when the condition holds, e.g. 'not_approved' "
        "means the request lacks approval, 'after_hours' means the request is after hours, "
        "'confidential' means the resource is confidential. Every condition value must be true.\n"
        "ambiguities: array of unclear-point objects.\n"
        "  Each has: field (condition name), policy_path ('$.rules[i].enabled' or "
        "'$.rules[i].require.<condition>'), question (plain English), answer_true, answer_false.\n"
        "  answer_false describes what happens when that condition is not required.\n"
        "other_roles, other_actions, other_resources: short lists of plausible values for "
        "this domain that are NOT used in any field, so requests outside the rules can be tested.\n"
        "unsupported_reason: if the requirement cannot be modeled, describe why (null if representable).\n"
        "Examples (NOT from the test sentences):\n"
        "Example 1: 'Do not allow sharing resumes during maintenance windows.'\n"
        "  conditions: {'in_maintenance_window': true}.\n"
        "Example 2: 'Do not allow sharing confidential documents without approval.'\n"
        "  conditions: {'not_approved': true}.\n"
        "Example 3: 'Only managers can delete files.'\n"
        "  field: who=['manager'], action='delete', file='file', block_or_allow='allow', conditions={}.\n"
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
    for field in fields:
        conditions = getattr(field, "conditions", None) or {}
        bad = [name for name, holds in conditions.items() if holds is not True]
        if bad:
            raise ValueError(
                "conditions must map positive condition names to true: " + ", ".join(bad)
            )

    # Build vocabulary from structured fields, plus model-suggested outside-rule values
    base_roles = sorted({r for f in fields for r in f.who})
    base_actions = sorted({f.action for f in fields})
    base_resources = sorted({f.file for f in fields})
    all_conditions = sorted({c for f in fields for c in (f.conditions or {}).keys()})

    extra_roles = _extras(getattr(s, "other_roles", []), base_roles)
    extra_actions = _extras(getattr(s, "other_actions", []), base_actions)
    extra_resources = _extras(getattr(s, "other_resources", []), base_resources)

    vocabulary = Vocabulary(
        roles=_dedupe((base_roles or ["employee"]) + extra_roles),
        actions=_dedupe((base_actions or ["share"]) + extra_actions),
        resources=_dedupe((base_resources or ["file"]) + extra_resources),
        attributes=all_conditions,
    )

    # Build Policy rules deterministically from structured fields
    rules = []
    for i, f in enumerate(fields):
        require = {name: True for name in (f.conditions or {})}
        rules.append(Rule(
            id=f"rule_{i}",
            effect=f.block_or_allow,
            roles=f.who,
            actions=[f.action],
            resource=f.file,
            require=require,
            enabled=True,
        ))
    # Ensure we have matching allow rules for conditional deny rules on the same resource/action
    for r in list(rules):
        if r.effect == "deny" and r.require:
            if not any(a.effect == "allow" and a.resource == r.resource and a.actions == r.actions
                       for a in rules):
                rules.append(Rule(id=f"rule_{len(rules)}", effect="allow", roles=r.roles,
                                  actions=r.actions, resource=r.resource, require={}, enabled=True))

    base_policy = Policy(rules=rules)

    # Generate probe requests - includes combinations outside the rules via extra vocabulary
    probes = list(generate_probes(vocabulary))

    # Validate ambiguities: each policy_path must change exactly one field via set_field,
    # AND must change the policy in a way that affects probe evaluations.
    # Drop ambiguities whose path doesn't exist, doesn't change policy, or has no impact on any probe.
    validated_ambiguities = []
    amb_idx = 1
    for da in s.ambiguities:
        try:
            m = PATH.match(da.policy_path)
            if m and m[3] and m[3] not in vocabulary.attributes:
                continue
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

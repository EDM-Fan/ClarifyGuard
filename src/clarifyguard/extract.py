"""Stages 1-2: draft a scenario for HUMAN REVIEW.
Usage: python -m clarifyguard.extract R002 healthcare "requirement text" """
import re
import sys
from typing import Literal, List
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

from .llm_client import chat_json
from .schemas import Scenario, Vocabulary, Policy, Rule, Ambiguity
from .wording import condition_is_grounded, humanize, phrase_action_object

_ACTION_SPLIT = re.compile(r"\s*(?:,|;|&|\band\b|\bor\b)\s*", re.IGNORECASE)
_DUTY_WORDS = {
    "notify", "notifies", "notified", "notification", "notifications",
    "log", "logs", "logged", "logging",
    "audit", "audits", "audited", "alert", "alerts", "alerted",
    "remind", "reminds", "reminded", "send", "sends", "sent", "sending",
}
_DUTY_TRIGGER = re.compile(
    r"\b(?:if|when|after|before|once|upon|unless|while|must|shall|should|"
    r"will|would|also|then|and|or|is|are|was|were|be|being|been|"
    r"needs?\s+to|has\s+to|have\s+to)\b",
    re.IGNORECASE,
)


def _split_actions(action: str) -> list[str]:
    parts = [part.strip() for part in _ACTION_SPLIT.split(action or "") if part.strip()]
    return parts or [(action or "").strip() or "act"]


def _duty_token(text: str) -> str | None:
    for match in re.finditer(r"[A-Za-z]+", text.lower()):
        word = match.group(0)
        if word not in _DUTY_WORDS:
            continue
        if word in ("log", "logs") and re.match(
                r"\s*(?:in|on|out|into)\b", text[match.end():], re.IGNORECASE):
            continue
        return word
    return None


def _duty_in_text(text: str) -> str | None:
    """Find a duty word used in a conditional/coordinated/passive clause, not a plain noun."""
    for match in re.finditer(r"[A-Za-z]+", text):
        word = match.group(0).lower()
        if word not in _DUTY_WORDS:
            continue
        if word in ("log", "logs") and re.match(
                r"\s*(?:in|on|out|into)\b", text[match.end():], re.IGNORECASE):
            continue
        before = text[:match.start()]
        boundary = max(before.rfind(","), before.rfind(";"), before.rfind("."))
        clause_before = before[boundary + 1:]
        if _DUTY_TRIGGER.search(clause_before):
            return word
    return None


def _unsupported_scenario(rid: str, domain: str, text: str, reason: str) -> Scenario:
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
        unsupported_reason=reason,
        reviewed=False,
        answers={},
    )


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
                "condition values must be true; rename negative conditions positively "
                "and omit conditions that do not hold. Problem conditions: "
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


def _condition_ambiguity_text(attr: str, p_true: Policy, p_false: Policy,
                              probes, evaluate_fn) -> tuple[str, str, str]:
    """Describe a condition answer from the actual decisions set_field produces."""
    label = humanize(attr)
    total = len(probes)
    allowed_true = sum(evaluate_fn(p_true, q) == "Allow" for q in probes)
    allowed_false = sum(evaluate_fn(p_false, q) == "Allow" for q in probes)
    if allowed_true < allowed_false:
        true_dir, false_dir = "fewer", "more"
    elif allowed_true > allowed_false:
        true_dir, false_dir = "more", "fewer"
    else:
        true_dir = false_dir = "a different set of"
    question = f"Should this rule require {label}?"
    answer_true = (
        f"Yes, require {label}: it allows {true_dir} test requests "
        f"({allowed_true} of {total} allowed)."
    )
    answer_false = (
        f"No, do not require {label}: it allows {false_dir} test requests "
        f"({allowed_false} of {total} allowed)."
    )
    return question, answer_true, answer_false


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
        "  Only include conditions the sentence explicitly requires. Every condition name "
        "must be a positive snake_case phrase built from words in the sentence and must be "
        "true only when that sentence condition holds. Never invent conditions from general "
        "knowledge and never copy words from these instructions or examples unless the "
        "sentence itself states them. Every condition value must be true; never output a "
        "condition whose value is false, omit it instead.\n"
        "  Use a separate field for each action; never combine actions in one field "
        "(for example, 'collect and use' must become two fields).\n"
        "  Duties that happen alongside or after an action (such as notify, log, send email, "
        "audit, or alert) are not conditions. If the sentence requires such a duty, set "
        "unsupported_reason explaining that the duty cannot be modeled as a condition, and "
        "leave fields and ambiguities empty.\n"
        "  For a rule that only prohibits something, do not add an allow rule; code will ask "
        "whether everyone else is still allowed.\n"
        "ambiguities: array of unclear-point objects.\n"
        "  Each has: field (condition name), policy_path ('$.rules[i].enabled' or "
        "'$.rules[i].require.<condition>'), question (plain English), answer_true, answer_false.\n"
        "  answer_false describes what happens when that condition is not required.\n"
        "other_roles, other_actions, other_resources: short lists of plausible values for "
        "this domain that are NOT used in any field, so requests outside the rules can be tested.\n"
        "unsupported_reason: if the requirement cannot be modeled, describe why (null if representable).\n"
        "Example (format only; never copy its words unless the sentence itself uses them):\n"
        "  Sentence: 'Only managers can delete files.'\n"
        "  field: who=['manager'], action='delete', file='file', block_or_allow='allow', conditions={}.\n"
        "Return only the JSON object.",
        DraftScenario)

    # Check if sentence is unsupported
    if s.unsupported_reason:
        return _unsupported_scenario(rid, domain, text, s.unsupported_reason)

    fields = s.fields
    for field in fields:
        conditions = getattr(field, "conditions", None) or {}
        bad = [name for name, holds in conditions.items() if holds is not True]
        if bad:
            raise ValueError(
                "conditions must map positive condition names to true: " + ", ".join(bad)
            )

    # Duties such as notify/log are side effects, not conditions.
    duty = None
    for field in fields:
        for condition_name in (field.conditions or {}):
            duty = _duty_token(condition_name)
            if duty:
                break
        if duty:
            break
    actions = [a for f in fields for a in _split_actions(f.action)]
    duty_actions = [a for a in actions if _duty_token(a)]
    if duty_actions and len(duty_actions) < len(actions):
        duty = _duty_token(duty_actions[0])
    if not duty and not (actions and len(duty_actions) == len(actions)):
        duty = _duty_in_text(text)
    if duty:
        return _unsupported_scenario(
            rid, domain, text,
            f"Duty '{duty}' happens alongside or after the action and cannot be modeled "
            "as a condition",
        )

    # Every condition must be supported by the sentence; never use a hallucinated
    # or leaked condition silently.
    ungrounded = _dedupe([
        condition
        for field in fields
        for condition in (field.conditions or {})
        if not condition_is_grounded(condition, text)
    ])
    if ungrounded:
        return _unsupported_scenario(
            rid, domain, text,
            "Condition(s) not supported by the sentence: " + ", ".join(ungrounded),
        )

    # Build vocabulary from structured fields, plus model-suggested outside-rule values
    base_roles = sorted({r for f in fields for r in f.who})
    base_actions = sorted({a for f in fields for a in _split_actions(f.action)})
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
    for f in fields:
        require = {name: True for name in (f.conditions or {})}
        for action in _split_actions(f.action):
            rules.append(Rule(
                id=f"rule_{len(rules)}",
                effect=f.block_or_allow,
                roles=f.who,
                actions=[action],
                resource=f.file,
                require=require,
                enabled=True,
            ))

    # A policy with only deny rules would deny everyone under default-deny semantics.
    # Add a disabled allow candidate and ask whether everyone else should be allowed.
    deny_questions = []
    seen_deny_groups = set()
    for r in list(rules):
        if r.effect != "deny":
            continue
        group = (tuple(r.actions), r.resource)
        if group in seen_deny_groups:
            continue
        seen_deny_groups.add(group)
        has_allow = any(
            a.effect == "allow" and a.enabled
            and a.actions == r.actions and a.resource == r.resource
            for a in rules
        )
        if has_allow:
            continue
        action = r.actions[0]
        action_phrase = phrase_action_object(action, r.resource)
        candidate_idx = len(rules)
        rules.append(Rule(
            id=f"rule_{candidate_idx}",
            effect="allow",
            roles=list(vocabulary.roles),
            actions=[action],
            resource=r.resource,
            require={},
            enabled=False,
        ))
        deny_questions.append(DraftAmbiguity(
            field=f"allow_others_{action}_{r.resource}",
            policy_path=f"$.rules[{candidate_idx}].enabled",
            question=f"Should everyone else still be allowed to {action_phrase}?",
            answer_true=f"Yes, allow other requests to {action_phrase} unless a block rule applies",
            answer_false=f"No, deny all requests to {action_phrase}, even those not explicitly blocked",
        ))

    base_policy = Policy(rules=rules)

    # Generate probe requests - includes combinations outside the rules via extra vocabulary
    probes = list(generate_probes(vocabulary))

    # Validate ambiguities: each policy_path must change exactly one field via set_field,
    # AND must change the policy in a way that affects probe evaluations.
    # Drop ambiguities whose path doesn't exist, doesn't change policy, or has no impact on any probe.
    validated_ambiguities = []
    amb_idx = 1
    for da in deny_questions + list(s.ambiguities):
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
        if m and m[3]:
            question, answer_true, answer_false = _condition_ambiguity_text(
                m[3], p1, p2, probes, evaluate)
        else:
            question, answer_true, answer_false = (
                da.question, da.answer_true, da.answer_false)
        validated_ambiguities.append(Ambiguity(
            ambiguity_id=f"A{amb_idx}",
            field=da.field,
            policy_path=da.policy_path,
            possible_values=[True, False],
            question=question,
            answer_true=answer_true,
            answer_false=answer_false,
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

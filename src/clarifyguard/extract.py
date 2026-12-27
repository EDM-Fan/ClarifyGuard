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
    location: Literal["inside", "outside", "any"] = Field(
        description="where the rule applies")


class DraftFields(BaseModel):
    """Wrapper for the list of draft fields sent to the LLM."""
    fields: List[DraftField]


def draft(rid: str, domain: str, text: str) -> Scenario:
    """Generate a draft scenario from a natural language requirement.

    The LLM returns structured fields (DraftField); rules are built deterministically
    in Python to guarantee correct effect/require logic (no inverted deny/allow).
    """
    s = chat_json(
        f"requirement_id={rid}, domain={domain}\nRequirement: {text}\n"
        "Return a JSON array of structured draft fields, one object per rule.\n"
        "Each object must have exactly these keys:\n"
        "  who: list of roles (strings), e.g. [\"employee\"] or [\"employee\", \"contractor\"]\n"
        "  action: the action being controlled, e.g. \"share\" or \"download\"\n"
        "  file: the resource being shared, e.g. \"pdf\" or \"docx\"\n"
        "  block_or_allow: \"allow\" or \"deny\"\n"
        "  location: \"inside\" | \"outside\" | \"any\" — where the control applies\n"
        "For example, \"Do not allow sharing pdfs outside the company\" produces:\n"
        "[{\"who\": [\"employee\", \"contractor\"], \"action\": \"share\", \"file\": \"pdf\", "
        "\"block_or_allow\": \"deny\", \"location\": \"outside\"},"
        " {\"who\": [\"employee\", \"contractor\"], \"action\": \"share\", \"file\": \"pdf\", "
        "\"block_or_allow\": \"allow\", \"location\": \"any\"}]\n"
        "Note: With default deny semantics, an allow rule with location='any' means "
        "everyone can do it. A deny rule with location='outside' means deny when "
        "outside_company=true (block outside). Use 'outside_company' attribute "
        "for outside controls.\n"
        "Return only the JSON array.",
        DraftFields)
    fields = s.fields

    # Build vocabulary from structured fields
    all_roles = sorted({r for f in fields for r in f.who})
    all_actions = sorted({f.action for f in fields})
    all_resources = sorted({f.file for f in fields})

    # Use only outside_company attribute (not inside_company)
    vocabulary = Vocabulary(
        roles=all_roles or ["employee"],
        actions=all_actions or ["share"],
        resources=all_resources or ["pdf"],
        attributes=["outside_company"],
    )

    # Build Policy rules deterministically from structured fields
    rules = []
    for i, f in enumerate(fields):
        require = {}
        if f.location == "outside":
            # Use outside_company: deny applies when outside_company=True
            require = {"outside_company": True}
        # location="inside" means require={} (applies everywhere by default; deny overrides)
        # location="any" means require={} (applies everywhere)
        rules.append(Rule(
            id=f"rule_{i}",
            effect=f.block_or_allow,
            roles=f.who,
            actions=[f.action],
            resource=f.file,
            require=require,
            enabled=True,
        ))
    # A conditional block needs a matching allow, or everything is denied
    for r in list(rules):
        if r.effect == "deny" and r.require and not any(
                a.effect == "allow" and a.resource == r.resource and a.actions == r.actions
                for a in rules):
            rules.append(Rule(id=f"rule_{len(rules)}", effect="allow", roles=r.roles,
                              actions=r.actions, resource=r.resource, require={}, enabled=True))
    base_policy = Policy(rules=rules)

    # Build ambiguities based on what the requirement leaves unclear.
    # All policy_paths must be supported by set_field: $.rules[i].enabled
    # or $.rules[i].require.<attribute>.
    ambiguities = []
    amb_idx = 1

    # Role ambiguities: if multiple roles, ask whether each should be included
    # (policy_path stays $.rules[0].enabled since roles can't be changed via set_field;
    #  instead we ask whether each role group should be included in the ruleset)
    if len(all_roles) > 1:
        ambiguities.append(Ambiguity(
            ambiguity_id=f"A{amb_idx}",
            field="rule_0.enabled",
            policy_path="$.rules[0].enabled",
            possible_values=[True, False],
            question=f"Should the rules apply to all listed roles ({', '.join(all_roles)}), or only some?",
            answer_true="Yes, apply to all listed roles",
            answer_false="No, restrict to fewer roles",
        ))
        amb_idx += 1

    # Location ambiguity: outside vs anywhere
    has_outside = any("outside_company" in r.require for r in base_policy.rules)
    if has_outside:
        ambiguities.append(Ambiguity(
            ambiguity_id=f"A{amb_idx}",
            field="rule_0.require.outside_company",
            policy_path="$.rules[0].require.outside_company",
            possible_values=[True, False],
            question="Should this rule apply when outside the company?",
            answer_true="Yes, the rule applies when outside the company",
            answer_false="No, the rule applies everywhere (inside and outside)",
        ))
        amb_idx += 1

    ambiguities = [q for q in ambiguities if ".require." in q.policy_path]
    # Outside-company block: ask whether contractors are included
    blocks = [r for r in rules if r.effect == "deny" and "outside_company" in r.require]
    if blocks and "contractor" not in text.lower():
        first = blocks[0]
        if "contractor" not in vocabulary.roles:
            vocabulary.roles.append("contractor")
        rules = [r for r in rules if not (r.effect == "deny" and r.roles == ["contractor"])]
        for r in rules:
            if r.effect == "allow" and "contractor" not in r.roles:
                r.roles = r.roles + ["contractor"]
            if r.effect == "deny":
                r.roles = [x for x in r.roles if x != "contractor"]
        rules.append(Rule(id="contractor_block", effect="deny", roles=["contractor"],
                          actions=first.actions, resource=first.resource,
                          require=dict(first.require), enabled=True))
        base_policy = Policy(rules=rules)
        ambiguities = [Ambiguity(
            ambiguity_id="contractors", field="contractors",
            policy_path="$.rules[%d].enabled" % (len(rules) - 1),
            possible_values=[True, False],
            question="Does this block also apply to contractors?",
            answer_true="Yes, block contractors too",
            answer_false="No, contractors may share outside")]
    scenario = Scenario(
        requirement_id=rid,
        domain=domain,
        original_text=text,
        vocabulary=vocabulary,
        base_policy=base_policy,
        ambiguities=ambiguities,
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
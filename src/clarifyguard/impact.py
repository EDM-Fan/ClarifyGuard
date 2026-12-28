"""Stage 3: build P1/P2, validate them, compute D(a)."""
import itertools
import re
from dataclasses import dataclass

from .evaluator import evaluate
from .schemas import Ambiguity, Policy, Request, Scenario, Vocabulary

PATH = re.compile(r"^\$\.rules\[(\d+)\]\.(?:(enabled)|require\.(\w+))$")


def set_field(policy: Policy, path: str, value: bool) -> Policy:
    m = PATH.match(path)
    if not m:
        raise ValueError(f"unsupported policy_path: {path}")
    new = policy.model_copy(deep=True)
    rule = new.rules[int(m[1])]
    if m[2]:
        rule.enabled = value
    else:
        attr = m[3]
        if value:
            rule.require[attr] = True
        else:
            rule.require.pop(attr, None)
    return new


def diff_count(a, b) -> int:
    if isinstance(a, dict) and isinstance(b, dict):
        return sum(diff_count(a.get(k), b.get(k)) for k in a.keys() | b.keys())
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return sum(map(diff_count, a, b))
    return int(a != b)


def generate_probes(v: Vocabulary) -> list[Request]:
    combos = itertools.product(
        v.roles, v.actions, v.resources,
        itertools.product([False, True], repeat=len(v.attributes)))
    return [Request(id=f"I{i:04}", role=r, action=a, resource=res,
                    attrs=dict(zip(v.attributes, bits)))
            for i, (r, a, res, bits) in enumerate(combos)]


def check_policy(policy: Policy, anchors: list[Request]) -> list[str]:
    """Schema round trip, rule conflicts, anchor probes. Empty list = valid."""
    try:
        Policy.model_validate_json(policy.model_dump_json())
    except ValueError as e:
        return [f"schema: {e}"]
    errors = []
    on = [r for r in policy.rules if r.enabled]
    for x, y in itertools.combinations(on, 2):
        same = (set(x.roles), set(x.actions), x.resource, x.require) == \
               (set(y.roles), set(y.actions), y.resource, y.require)
        if same and x.effect != y.effect:
            errors.append(f"conflict: {x.id} vs {y.id}")
    errors += [f"anchor {a.id}" for a in anchors if evaluate(policy, a) != a.expected]
    return errors


@dataclass
class Impact:
    amb: Ambiguity
    score: float | None  # None = Unverified, never treated as 0
    allow_expanding: int = 0
    deny_expanding: int = 0
    reason: str = ""


def score(s: Scenario, current: Policy, amb: Ambiguity,
          probes: list[Request], anchors: list[Request]) -> Impact:
    m = PATH.match(amb.policy_path)
    if m and m[3] and m[3] not in s.vocabulary.attributes:
        return Impact(amb, None, reason=f"unknown condition: {m[3]}")
    try:
        p1, p2 = (set_field(current, amb.policy_path, v) for v in amb.possible_values)
    except (ValueError, IndexError) as e:
        return Impact(amb, None, reason=str(e))
    if diff_count(p1.model_dump(), p2.model_dump()) != 1:
        return Impact(amb, None, reason="diff is not exactly one field")
    errors = check_policy(p1, anchors) + check_policy(p2, anchors)
    if errors or not probes:
        return Impact(amb, None, reason="; ".join(errors) or "no probes")
    flips = up = down = 0
    for q in probes:
        now, d1, d2 = evaluate(current, q), evaluate(p1, q), evaluate(p2, q)
        flips += d1 != d2
        up += now == "Deny" and "Allow" in (d1, d2)
        down += now == "Allow" and "Deny" in (d1, d2)
    return Impact(amb, flips / len(probes), up, down)

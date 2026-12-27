"""Deterministic evaluator: default Deny, deny overrides allow,
a missing attribute counts as False."""
from .schemas import Policy, Request


def evaluate(policy: Policy, req: Request) -> str:
    effects = {
        r.effect for r in policy.rules
        if r.enabled and req.role in r.roles and req.action in r.actions
        and req.resource == r.resource
        and all(req.attrs.get(a, False) for a, needed in r.require.items() if needed)
    }
    return "Allow" if effects == {"allow"} else "Deny"

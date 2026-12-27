"""Stage 4: rank, ask, update, re-rank.
Interactive: python -m clarifyguard.clarify R001 [K]"""
import sys

from .impact import score, set_field


def rank(s, policy, pending, probes, anchors):
    """Returns (ranked, unverified). Ties: more allow-expanding flips, then id."""
    results = [score(s, policy, a, probes, anchors) for a in pending]
    ranked = sorted((r for r in results if r.score is not None),
                    key=lambda r: (-r.score, -r.allow_expanding, r.amb.ambiguity_id))
    return ranked, [r for r in results if r.score is None]


def clarify(s, k, answer, probes, anchors, strategy="impact", order=None):
    """strategy: impact (B5) | fixed (B3) | order (B4, using `order`)."""
    policy, pending, asked, answers = s.base_policy, list(s.ambiguities), [], {}
    unverified = {}
    while pending and len(asked) < k:
        if strategy == "impact":
            ranked, bad = rank(s, policy, pending, probes, anchors)
            unverified.update({r.amb.ambiguity_id: r.reason for r in bad})
            if not ranked or ranked[0].score == 0:
                break  # nothing left that changes a decision
            amb = ranked[0].amb
        elif strategy == "order":
            amb = min(pending, key=lambda a: order.index(a.ambiguity_id))
        else:
            amb = pending[0]
        value = answer(amb)
        pending.remove(amb)
        asked.append(amb.ambiguity_id)
        answers[amb.ambiguity_id] = value
        policy = set_field(policy, amb.policy_path, value)
    return policy, asked, answers, unverified


def ask_user(amb):
    a, b = amb.possible_values
    reply = ""
    while reply not in ("1", "2"):
        reply = input(f"{amb.question}\n  1) {amb.field}={a}\n  2) {amb.field}={b}\n> ").strip()
    return amb.possible_values[int(reply) - 1]


if __name__ == "__main__":
    from .experiment import load
    from .impact import check_policy

    s, probes, anchors, _ = load(sys.argv[1])
    k = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    policy, asked, _, unverified = clarify(s, k, ask_user, probes, anchors)
    errors = check_policy(policy, anchors)
    print(policy.model_dump_json(indent=2))
    print("Asked:", asked)
    print("Needs_Human_Review:" if errors or unverified else "Validated policy",
          errors or unverified or "")

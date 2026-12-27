"""B1-B5 runner.
Offline (no API key): python -m clarifyguard.experiment
With LLM:             python -m clarifyguard.experiment --llm --runs 3"""
import argparse
import json
from pathlib import Path

import pandas as pd

from .clarify import clarify
from .evaluator import evaluate
from .impact import check_policy, generate_probes, set_field
from .llm_client import chat_json
from .schemas import Policy, Request, Scenario
from .synthesize import synthesize

DATA = Path("data")


def read_requests(folder, rid):
    path = DATA / folder / f"{rid}.json"
    return [Request.model_validate(x) for x in json.loads(path.read_text())]


def load(rid):
    s = Scenario.model_validate_json((DATA / "scenarios" / f"{rid}.json").read_text())
    if not s.reviewed:
        raise SystemExit(f"{rid} has not been human-reviewed")
    path = DATA / "impact_probes" / f"{rid}.json"
    if not path.exists():  # generate once, then review by hand
        path.write_text(json.dumps([q.model_dump() for q in generate_probes(s.vocabulary)], indent=1))
    anchors = read_requests("anchor_probes", rid)
    return s, read_requests("impact_probes", rid), anchors, lambda: read_requests("held_out", rid)


def disagreement_order(s, samples=5):
    """B4 (SPE+HL-style): sample policies, rank fields by how often samples disagree."""
    prompt = (f"Requirement: {s.original_text}\nFill every field of this policy template "
              f"with your best reading; keep its structure: {s.base_policy.model_dump_json()}")
    policies = [chat_json(f"{prompt}\nSample {i}: pick one plausible reading.", Policy)
                for i in range(samples)]

    def disagreement(a):
        values = []
        for p in policies:
            try:
                same = [set_field(p, a.policy_path, v) == p for v in (True, False)]
                values.append(same[0])
            except (ValueError, IndexError):
                pass
        return min(values.count(True), values.count(False))

    return [a.ambiguity_id for a in sorted(s.ambiguities, key=disagreement, reverse=True)]


def metrics(policy, held_out):
    pairs = [(q.expected, evaluate(policy, q)) for q in held_out]
    deny = [got for exp, got in pairs if exp == "Deny"]
    allow = [got for exp, got in pairs if exp == "Allow"]
    return {"accuracy": sum(e == g for e, g in pairs) / len(pairs),
            "false_allow": deny.count("Allow") / len(deny) if deny else None,
            "false_deny": allow.count("Deny") / len(allow) if allow else None}


def run_one(s, config, k, probes, anchors, use_llm, order):
    scripted = lambda a: s.answers[a.ambiguity_id]
    policy, asked, answers, unverified, notes = s.base_policy, [], {}, {}, []
    if config == "B2":
        notes = s.generic_answers[:k]
        asked = notes
    elif config != "B1":
        strategy = {"B3": "fixed", "B4": "order", "B5": "impact"}[config]
        policy, asked, answers, unverified = clarify(
            s, k, scripted, probes, anchors, strategy, order)
        notes = [f"{a.question} {a.field}={answers[a.ambiguity_id]}"
                 for a in s.ambiguities if a.ambiguity_id in answers]
    if use_llm:
        policy, errors = synthesize(s, notes, anchors)
    else:
        errors = check_policy(policy, anchors)
    review = bool(errors or unverified)
    return (None if errors else policy), {
        "questions": len(asked), "unverified": len(unverified), "needs_review": review}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", action="store_true")
    ap.add_argument("--runs", type=int, default=1)
    args = ap.parse_args()
    configs = ["B1", "B2", "B3", "B4", "B5"] if args.llm else ["B1", "B3", "B5"]
    rows = []
    for path in sorted((DATA / "scenarios").glob("*.json")):
        s, probes, anchors, held_out = load(path.stem)
        for run in range(args.runs):
            order = disagreement_order(s) if args.llm else None
            for config in configs:
                for k in range(4):
                    policy, row = run_one(s, config, k, probes, anchors, args.llm, order)
                    # Held-out set is read only after the policy is fixed.
                    rows.append({"scenario": s.requirement_id, "run": run, "config": config,
                                 "K": k, **row, **(metrics(policy, held_out()) if policy else {})})
    df = pd.DataFrame(rows)
    out = Path("results") / ("llm.csv" if args.llm else "offline.csv")
    df.to_csv(out, index=False)
    print(df.groupby(["config", "K"]).mean(numeric_only=True).drop(columns="run").round(3))
    print(f"Saved {out}")


if __name__ == "__main__":
    main()

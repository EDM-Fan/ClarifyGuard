#!/usr/bin/env python3
"""Batch draft sentences from dataset_selection.json through Ollama.

Usage: python scripts/batch_draft.py

Outputs a CSV with columns:
  source_id, text, status, draft_rules, failure_reason

status: supported, unsupported, failed
draft_rules: plain English rules (one per line), or empty for unsupported/failed
"""

import csv
import json
from pathlib import Path

from clarifyguard.extract import draft
from clarifyguard.schemas import Scenario


INPUT_PATH = Path("dataset_selection.json")
OUTPUT_PATH = Path("batch_results.csv")


def _rule_sentence(rule) -> str:
    """Convert a rule to a plain English sentence with dynamic conditions."""
    effect = "Block" if rule.effect == "deny" else "Allow"
    roles_str = ", ".join(rule.roles) if "*" not in rule.roles else "everyone"
    actions_str = ", ".join(rule.actions)
    resource = rule.resource

    # Build condition text from require dict
    if rule.require:
        conds = []
        for attr, val in rule.require.items():
            if attr == "outside_company":
                if val:
                    conds.append("outside the company")
            else:
                conds.append(attr)
        if conds:
            cond_text = " when " + " and ".join(conds)
        else:
            cond_text = ""
    else:
        cond_text = ""

    return f"{effect} {actions_str} on {resource} by {roles_str}{cond_text}"


def main():
    data = json.loads(INPUT_PATH.read_text())
    sentences = data["sentences"]

    results = []
    supported_count = 0
    unsupported_count = 0
    failed_count = 0

    for s in sentences:
        source_id = s["source_id"]
        text = s["text"]

        try:
            scenario = draft(f"DS_{source_id}", "file_sharing", text)

            if scenario.unsupported_reason:
                status = "unsupported"
                rules_text = f"Cannot represent: {scenario.unsupported_reason}"
                unsupported_count += 1
                print(f"[UNSUPPORTED] {source_id}: {text[:50]}...")
                print(f"  Reason: {scenario.unsupported_reason}")
            else:
                status = "supported"
                # Build plain English rules
                rules_lines = []
                for rule in scenario.base_policy.rules:
                    if rule.enabled:
                        rules_lines.append(_rule_sentence(rule))
                rules_text = "\n".join(rules_lines) if rules_lines else "No rules"
                supported_count += 1
                print(f"[SUPPORTED] {source_id}: {text[:50]}...")
                print(f"  Rules: {len(scenario.base_policy.rules)}")
                for rl in rules_lines[:3]:  # Show first 3 rules
                    print(f"    - {rl}")

            results.append({
                "source_id": source_id,
                "text": text,
                "status": status,
                "draft_rules": rules_text,
                "failure_reason": "",
            })

        except Exception as e:
            results.append({
                "source_id": source_id,
                "text": text,
                "status": "failed",
                "draft_rules": "",
                "failure_reason": str(e),
            })
            failed_count += 1
            print(f"[FAIL] {source_id}: {text[:50]}... - {e}")

    with open(OUTPUT_PATH, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["source_id", "text", "status", "draft_rules", "failure_reason"])
        writer.writeheader()
        writer.writerows(results)

    total = len(results)
    print(f"\n{'='*60}")
    print(f"SUMMARY: {total} sentences processed")
    print(f"  Supported:  {supported_count}")
    print(f"  Unsupported: {unsupported_count}")
    print(f"  Failed:     {failed_count}")
    print(f"Results saved to: {OUTPUT_PATH}")

    if failed_count > 0:
        print(f"\nWARNING: {failed_count} sentence(s) failed!")


if __name__ == "__main__":
    main()
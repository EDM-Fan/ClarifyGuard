#!/usr/bin/env python3
"""Batch draft sentences from dataset_selection.json through Ollama.

Usage: python scripts/batch_draft.py

Outputs a CSV with columns:
  source_id, text, status, draft_rules, clarifying_questions, failure_reason

status: supported, unsupported, failed
text: the original sentence
draft_rules: plain English rules (one per line), or empty for unsupported/failed
clarifying_questions: JSON list of every clarifying question with answer_true/answer_false
failure_reason: error message for failed rows
"""

import csv
import json
from pathlib import Path

from clarifyguard.extract import draft
from clarifyguard.schemas import Scenario
from clarifyguard.wording import humanize, phrase_action_object


INPUT_PATH = Path("dataset_selection.json")
OUTPUT_PATH = Path("batch_results.csv")


def _rule_sentence(rule) -> str:
    """Convert a rule to a plain English sentence with dynamic conditions."""
    effect = "Block" if rule.effect == "deny" else "Allow"
    roles_str = ", ".join(rule.roles) if "*" not in rule.roles else "everyone"
    actions_str = ", ".join(rule.actions)
    action_phrase = phrase_action_object(actions_str, rule.resource, " on ")

    # Build condition text from require dict
    conds = []
    for attr, needed in rule.require.items():
        label = humanize(attr)
        if needed:
            conds.append(label)
        else:
            conds.append("not " + label)
    cond_text = " when " + " and ".join(conds) if conds else ""

    return f"{effect} {action_phrase} by {roles_str}{cond_text}"


def _clarifying_questions(scenario: Scenario) -> str:
    """Serialize every clarifying question with both answers for the CSV."""
    questions = [
        {
            "question": amb.question,
            "answer_true": amb.answer_true,
            "answer_false": amb.answer_false,
        }
        for amb in scenario.ambiguities
    ]
    return json.dumps(questions, ensure_ascii=False)


OUTPUT_COLUMNS = [
    "source_id", "text", "status", "draft_rules", "clarifying_questions", "failure_reason",
]


def main():
    data = json.loads(INPUT_PATH.read_text(encoding="utf-8"))
    sentences = data["sentences"]

    results = []
    supported_count = 0
    unsupported_count = 0
    failed_count = 0
    no_question_count = 0
    total_questions = 0

    for s in sentences:
        source_id = s["source_id"]
        text = s["text"]

        try:
            scenario = draft(f"DS_{source_id}", "file_sharing", text)
            questions_json = _clarifying_questions(scenario)
            question_count = len(scenario.ambiguities)
            total_questions += question_count
            if question_count == 0:
                no_question_count += 1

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
            for amb in scenario.ambiguities:
                print(f"  Q: {amb.question}")
                print(f"    True:  {amb.answer_true}")
                print(f"    False: {amb.answer_false}")

            results.append({
                "source_id": source_id,
                "text": text,
                "status": status,
                "draft_rules": rules_text,
                "clarifying_questions": questions_json,
                "failure_reason": "",
            })

        except Exception as e:
            results.append({
                "source_id": source_id,
                "text": text,
                "status": "failed",
                "draft_rules": "",
                "clarifying_questions": "[]",
                "failure_reason": str(e),
            })
            failed_count += 1
            no_question_count += 1
            print(f"[FAIL] {source_id}: {text[:50]}... - {e}")

    with open(OUTPUT_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=OUTPUT_COLUMNS)
        writer.writeheader()
        writer.writerows(results)

    total = len(results)
    print(f"\n{'='*60}")
    print(f"SUMMARY: {total} sentences processed")
    print(f"  Supported:  {supported_count}")
    print(f"  Unsupported: {unsupported_count}")
    print(f"  Failed:     {failed_count}")
    print(f"  No questions: {no_question_count}")
    print(f"  Total questions: {total_questions}")
    print(f"Results saved to: {OUTPUT_PATH}")

    if failed_count > 0:
        print(f"\nWARNING: {failed_count} sentence(s) failed!")


if __name__ == "__main__":
    main()
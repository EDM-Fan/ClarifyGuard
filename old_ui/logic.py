"""Core logic for ClarifyGuard: policy schema, Ollama calls, and access checks."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

import ollama
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

MODEL_NAME = "qwen2.5:7b"


class ClarifyGuardError(Exception):
    """Readable error raised when Ollama is unavailable or returns invalid data."""


def _normalize_file_type(value: str) -> str:
    return value.strip().lower().lstrip(".")


def _normalize_domain(value: str) -> str:
    return value.strip().lower().lstrip("@")


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    effect: Literal["allow", "deny"]
    file_types: list[str] = Field(min_length=1)
    domains: list[str] = Field(min_length=1)
    domain_match: Literal["in", "not_in"]
    approval: Literal["any", "approved", "not_approved"]

    @field_validator("file_types")
    @classmethod
    def clean_file_types(cls, items: list[str]) -> list[str]:
        cleaned = [_normalize_file_type(item) for item in items if _normalize_file_type(item)]
        if not cleaned:
            raise ValueError("file_types must contain at least one non-empty value.")
        return cleaned

    @field_validator("domains")
    @classmethod
    def clean_domains(cls, items: list[str]) -> list[str]:
        cleaned = [_normalize_domain(item) for item in items if _normalize_domain(item)]
        if not cleaned:
            raise ValueError("domains must contain at least one non-empty value.")
        return cleaned


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rules: list[Rule]


class QuestionsOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    questions: list[str] = Field(max_length=5)

    @field_validator("questions")
    @classmethod
    def clean_questions(cls, items: list[str]) -> list[str]:
        return [q.strip() for q in items if q.strip()][:5]


@dataclass(frozen=True)
class Decision:
    decision: Literal["ALLOW", "DENY"]
    reason: str
    matched_rule: Rule | None
    matched_index: int | None


def _call_ollama_json(system_prompt: str, user_prompt: str, schema: dict) -> str:
    """Call the local Ollama model and return raw JSON text, or raise ClarifyGuardError."""
    try:
        response = ollama.chat(
            model=MODEL_NAME,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            format=schema,
            options={"temperature": 0},
        )
    except ollama.ResponseError as exc:
        detail = str(exc).strip() or "Unexpected model error."
        if "not found" in detail.lower():
            raise ClarifyGuardError(
                f"Ollama could not find the model '{MODEL_NAME}'. "
                f"Run: ollama pull {MODEL_NAME}"
            ) from exc
        raise ClarifyGuardError(f"Ollama returned an error: {detail}") from exc
    except (ConnectionError, OSError) as exc:
        raise ClarifyGuardError(
            "Could not reach Ollama. Make sure the Ollama app or service is running "
            f"(for example, run 'ollama serve') and '{MODEL_NAME}' is installed."
        ) from exc
    except Exception as exc:
        raise ClarifyGuardError(
            f"Could not communicate with Ollama: {exc}"
        ) from exc

    try:
        content = response["message"]["content"]
    except (KeyError, TypeError) as exc:
        raise ClarifyGuardError(
            "Ollama returned an unexpected response format."
        ) from exc

    if not isinstance(content, str) or not content.strip():
        raise ClarifyGuardError("Ollama returned an empty response.")

    return content


def _format_validation_error(exc: ValidationError) -> str:
    issues = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", ()))
        msg = err.get("msg", "invalid value")
        issues.append(f"{loc}: {msg}" if loc else msg)
    return "; ".join(issues)


def find_unclear_points(raw_rule: str) -> list[str]:
    """Ask the local LLM for up to 5 unclear points in a plain-English sharing rule."""
    text = raw_rule.strip()
    if not text:
        raise ClarifyGuardError("Please enter a file-sharing rule first.")

    system_prompt = (
        "You review plain-English file-sharing rules for ambiguities. "
        "Return JSON with only one key: 'questions', a list of up to 5 short, "
        "specific questions about missing facts needed to write exact policy rules. "
        "Always ask for concrete domain names if the rule says 'internal', 'external', "
        "'outside the company', or 'clients' without naming domains. "
        "Do NOT include example domain names like external.com or company.com inside the questions. "
        "Also ask about exact file extensions or whether approval is required if unclear. "
        "Do not add extra keys. Do not decide allow or deny."
    )
    user_prompt = f"File-sharing rule:\n{text}"

    raw_json = _call_ollama_json(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        schema=QuestionsOutput.model_json_schema(),
    )
    try:
        parsed = QuestionsOutput.model_validate_json(raw_json)
    except ValidationError as exc:
        raise ClarifyGuardError(
            f"Ollama returned bad question output: {_format_validation_error(exc)}"
        ) from exc

    return parsed.questions


def _extract_domains(text: str) -> list[str]:
    """Extract unique lowercase domain names (e.g. company.com, edu.in) in order."""
    matches = re.findall(r"\b(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}\b", text)
    seen: set[str] = set()
    domains: list[str] = []
    for match in matches:
        d = match.lower()
        if d not in seen:
            seen.add(d)
            domains.append(d)
    return domains


def _needs_approval_for_sharing(text: str) -> bool:
    """Return True when the user's rule/answers clearly require approval before sharing."""
    lower = text.lower()
    markers = (
        "without approval",
        "unapproved",
        "approval is required",
        "approval required",
        "require approval",
        "requires approval",
        "need approval",
        "needs approval",
        "yes unless",
    )
    return any(marker in lower for marker in markers)


def build_policy(raw_rule: str, qa_pairs: list[tuple[str, str]]) -> Policy:
    """Convert a rule and user clarifications into a strictly validated Policy."""
    text = raw_rule.strip()
    if not text:
        raise ClarifyGuardError("Please enter a file-sharing rule first.")

    qa_lines = "\n".join(
        f"Q: {question.strip()}\nA: {answer.strip() or '(no answer provided)'}"
        for question, answer in qa_pairs
    )

    system_prompt = (
        "You convert a file-sharing rule and its clarifications into a structured JSON policy. "
        "Return JSON with only one top-level key: 'rules', a list of rule objects. "
        "Each rule object must contain ONLY these 5 keys:\n"
        "- 'effect': 'allow' or 'deny'\n"
        "- 'file_types': non-empty list of lowercase extensions without dots (use ['*'] for any)\n"
        "- 'domains': non-empty list of lowercase domains without '@' (use ['*'] for any)\n"
        "- 'domain_match': 'in' or 'not_in'\n"
        "- 'approval': 'any', 'approved', or 'not_approved'\n\n"
        "Strict rules to avoid mistakes:\n"
        "1. 'without approval', 'unapproved', or 'yes, approval is required' ALWAYS means a DENY rule "
        "with approval = 'not_approved'. NEVER use approval = 'approved' on a DENY rule for "
        "unapproved sharing.\n"
        "2. 'outside the company', 'external', or 'everything except X, Y' means:\n"
        "   domain_match = 'not_in' and domains = ['x', 'y'] (the EXACT domains named in the answers).\n"
        "3. NEVER output domains=['*'] with domain_match='not_in'.\n"
        "4. If the user says 'yes unless it is a txt or md file', remember that our evaluator lets ANY "
        "matching DENY rule win — so do NOT emit a DENY rule with file_types=['*'] if txt/md should be allowed. "
        "Instead, describe only the restricted types or keep rules consistent and minimal.\n"
        "5. Do not include any extra keys or explanations.\n\n"
        "Example:\n"
        "Rule: Do not allow sharing PDF files outside the company without approval.\n"
        "Answers: company.com, edu.in are inside company; partners.com, clients.com are exempt; "
        "approval is also required for all other non-PDF files.\n"
        "Output: {\"rules\": [{\"effect\": \"deny\", \"file_types\": [\"*\"], "
        "\"domains\": [\"company.com\", \"edu.in\", \"partners.com\", \"clients.com\"], "
        "\"domain_match\": \"not_in\", \"approval\": \"not_approved\"}]}"
    )
    user_prompt = f"Original rule:\n{text}\n\nClarifications:\n{qa_lines or 'None'}"

    raw_json = _call_ollama_json(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        schema=Policy.model_json_schema(),
    )
    try:
        policy = Policy.model_validate_json(raw_json)
    except ValidationError as exc:
        raise ClarifyGuardError(
            f"Ollama returned an invalid policy: {_format_validation_error(exc)}"
        ) from exc

    answers_only = "\n".join(answer.strip() for _, answer in qa_pairs if answer.strip())
    user_text = f"{text}\n{answers_only}"
    user_domains = _extract_domains(user_text)
    requires_approval = _needs_approval_for_sharing(user_text)

    fixed_rules: list[Rule] = []
    for idx, rule in enumerate(policy.rules, start=1):
        # Drop hallucinated domains (e.g. 'external.com' copied from question examples)
        if "*" not in rule.domains and user_domains:
            kept = [d for d in rule.domains if d in user_domains]
            if not kept:
                rule = rule.model_copy(update={"domains": user_domains})
            elif len(kept) != len(rule.domains):
                rule = rule.model_copy(update={"domains": kept})

        # Recover from domains=['*'] + domain_match='not_in' using the user's named domains
        if "*" in rule.domains and rule.domain_match == "not_in":
            if user_domains:
                rule = rule.model_copy(update={"domains": user_domains})
            else:
                raise ClarifyGuardError(
                    f"Ollama generated an invalid Rule {idx} (domains=['*'] with domain_match='not_in' "
                    "matches nothing). Please mention a specific internal domain (for example, company.com) "
                    "in your answers and try again."
                )

        # Fix classic 7B negation flip: DENY with approval='approved' when user said 'without approval'
        if requires_approval and rule.effect == "deny" and rule.approval == "approved":
            rule = rule.model_copy(update={"approval": "not_approved"})

        # Drop clearly backwards blanket ALLOW rule for unapproved sharing when approval is required
        if (
            requires_approval
            and rule.effect == "allow"
            and rule.file_types == ["*"]
            and rule.domains == ["*"]
            and rule.domain_match == "in"
            and rule.approval == "not_approved"
        ):
            continue

        fixed_rules.append(rule)

    return Policy(rules=fixed_rules)


def describe_rule(rule: Rule) -> str:
    """Format a Policy Rule as a clear, plain-English register sentence."""
    action = rule.effect.upper()

    if "*" in rule.file_types:
        files_text = "any file type"
    else:
        files_text = ", ".join(ext.upper() for ext in rule.file_types) + " files"

    if "*" in rule.domains:
        domain_text = "any domain" if rule.domain_match == "in" else "no domain"
    else:
        joined = ", ".join(rule.domains)
        if rule.domain_match == "in":
            domain_text = f"domains in {joined}"
        else:
            domain_text = f"domains outside {joined}"

    approval_map = {
        "any": "regardless of approval",
        "approved": "when approved",
        "not_approved": "when not approved",
    }
    return f"{action} {files_text} to {domain_text}, {approval_map[rule.approval]}."


def rule_matches(rule: Rule, file_type: str, domain: str, approved: bool) -> bool:
    """Return True if a single rule matches the access request."""
    norm_type = _normalize_file_type(file_type)
    norm_domain = _normalize_domain(domain)

    file_ok = "*" in rule.file_types or norm_type in rule.file_types

    if "*" in rule.domains:
        domain_ok = rule.domain_match == "in"
    else:
        is_in = norm_domain in rule.domains
        domain_ok = is_in if rule.domain_match == "in" else not is_in

    if rule.approval == "any":
        approval_ok = True
    elif rule.approval == "approved":
        approval_ok = approved is True
    else:
        approval_ok = approved is False

    return file_ok and domain_ok and approval_ok


def evaluate_access(
    policy: Policy, file_type: str, domain: str, approved: bool
) -> Decision:
    """Decide ALLOW or DENY using plain Python. Any matching deny rule wins."""
    first_allow: tuple[int, Rule] | None = None

    for idx, rule in enumerate(policy.rules, start=1):
        if rule_matches(rule, file_type, domain, approved):
            if rule.effect == "deny":
                return Decision(
                    decision="DENY",
                    reason=f"Matched Rule {idx}: {describe_rule(rule)}",
                    matched_rule=rule,
                    matched_index=idx,
                )
            if first_allow is None:
                first_allow = (idx, rule)

    if first_allow is not None:
        idx, rule = first_allow
        return Decision(
            decision="ALLOW",
            reason=f"No deny rule matched. Matched Rule {idx}: {describe_rule(rule)}",
            matched_rule=rule,
            matched_index=idx,
        )

    return Decision(
        decision="ALLOW",
        reason="No deny rule matched.",
        matched_rule=None,
        matched_index=None,
    )

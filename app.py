"""ClarifyGuard — File-sharing policy and access check."""

import base64
import json
from pathlib import Path

import streamlit as st

from title_card import show_title_card

# Import core modules - do NOT import from old_ui
from clarifyguard.experiment import load
from clarifyguard.clarify import rank, set_field
from clarifyguard.impact import check_policy, generate_probes
from clarifyguard.evaluator import evaluate
from clarifyguard.schemas import Policy, Request, Ambiguity, Rule
from clarifyguard.wording import humanize, phrase_action_object

ASSETS_DIR = Path(__file__).parent / "assets"
LOGO_PATH = ASSETS_DIR / "logo.webp"


def _image_data_uri(path: Path, mime: str) -> str:
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _condition_label(name: str) -> str:
    return humanize(name)


def _request_sentence(req: Request) -> str:
    """Format a request as a plain English sentence with its conditions."""
    parts = [f"{req.role} wants to {phrase_action_object(req.action, req.resource)}"]
    conds = [_condition_label(attr) for attr, val in req.attrs.items() if val]
    if conds:
        parts.append(" when " + " and ".join(conds))
    return "".join(parts)


def _rule_sentence(rule) -> str:
    """Convert a rule to a plain English sentence with its conditions."""
    effect = "Block" if rule.effect == "deny" else "Allow"
    roles_str = ", ".join(rule.roles) if "*" not in rule.roles else "everyone"
    actions_str = ", ".join(rule.actions)
    action_phrase = phrase_action_object(actions_str, rule.resource, " on ")

    conds = []
    for attr, needed in rule.require.items():
        if needed:
            conds.append(_condition_label(attr))
        else:
            conds.append("not " + _condition_label(attr))
    cond_text = " when " + " and ".join(conds) if conds else ""

    return f"{effect} {action_phrase} by {roles_str}{cond_text}"


def _matches_any_rule(rule, req: Request) -> bool:
    if not rule.enabled:
        return False
    return (
        req.role in rule.roles
        and req.action in rule.actions
        and req.resource == rule.resource
        and all(req.attrs.get(attr, False) for attr, needed in rule.require.items() if needed)
    )


def _select_display_probes(policy: Policy, probes: list[Request], limit: int = 10) -> list[Request]:
    """Choose shown probes, guaranteeing some requests outside every rule when available."""
    outside = [q for q in probes if not any(_matches_any_rule(r, q) for r in policy.rules)]
    if not outside:
        return probes[:limit]
    chosen = outside[:min(3, limit)]
    chosen_ids = {id(q) for q in chosen}
    for q in probes:
        if len(chosen) >= limit:
            break
        if id(q) not in chosen_ids:
            chosen.append(q)
            chosen_ids.add(id(q))
    return chosen


def _policy_from_rule_edits(s, rule_edits) -> Policy:
    rules = []
    for idx, rule in enumerate(s.base_policy.rules):
        edits = rule_edits.get(idx, {})
        effect = edits.get("effect", "Allow" if rule.effect == "allow" else "Block")
        effect = "deny" if effect == "Block" else "allow"
        conditions = edits.get("conditions", list(rule.require.keys()))
        rules.append(Rule(
            id=rule.id,
            effect=effect,
            roles=edits.get("roles", rule.roles),
            actions=edits.get("actions", rule.actions),
            resource=edits.get("resource", rule.resource),
            require={name: True for name in conditions},
            enabled=rule.enabled,
        ))
    return Policy(rules=rules)


LOGO_URI = _image_data_uri(LOGO_PATH, "image/webp") if LOGO_PATH.exists() else ""

st.set_page_config(
    page_title="ClarifyGuard",
    page_icon=str(LOGO_PATH) if LOGO_PATH.exists() else None,
    layout="wide",
)
show_title_card()

# Session state initialization
defaults = {
    "mode": "input",  # input, drafting, clarify, done, unsupported
    "scenario": None,
    "probes": [],
    "anchors": [],
    "policy": None,
    "questions": [],
    "answers": [],
    "error": None,
    "draft_error": None,
    "unsupported_reason": None,
    "anchor_marks": {},  # req_index -> "Allow" or "Deny"
    "rule_edits": {},    # rule_index -> {effect, roles, actions, resource, location}
}
for key, val in defaults.items():
    if key not in st.session_state:
        st.session_state[key] = val

st.markdown(
    """
    <style>
    :root {
        --bg: #0f1318;
        --panel: #161c23;
        --panel-alt: #1c242e;
        --border: #2a3441;
        --ink: #e8eaed;
        --muted: #9aa5b1;
        --accent: #2e8b66;
        --accent-soft: rgba(46, 139, 102, 0.14);
        --deny: #d64545;
        --deny-soft: rgba(214, 69, 69, 0.12);
    }

    /* Hide Streamlit default menu, footer, and toolbar */
    #MainMenu, footer, header, [data-testid="stToolbar"], [data-testid="stDecoration"], [data-testid="stStatusWidget"] {
        display: none !important;
        visibility: hidden !important;
    }

    html, body, .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {
        background-color: var(--bg) !important;
        color: var(--ink) !important;
    }

    [data-testid="block-container"] {
        max-width: 820px;
        padding-top: 0 !important;
        padding-bottom: 2.5rem !important;
        padding-left: 1.5rem !important;
        padding-right: 1.5rem !important;
    }

    .masthead {
        display: flex;
        justify-content: flex-start;
        align-items: center;
        gap: 0.85rem;
        margin-bottom: 1.25rem;
    }
    .masthead-logo {
        width: 56px;
        height: 56px;
        border-radius: 8px;
        object-fit: cover;
        display: block;
    }
    .masthead-title {
        font-family: Georgia, "Times New Roman", serif;
        font-size: 1.65rem;
        font-weight: 700;
        color: var(--ink);
        letter-spacing: 0.01em;
    }

    [data-testid="stVerticalBlockBorderWrapper"] {
        background-color: var(--panel) !important;
        border: 1px solid var(--border) !important;
        border-radius: 6px !important;
        padding: 1.15rem 1.25rem !important;
        margin-bottom: 1.1rem !important;
    }

    .card-heading {
        font-family: Georgia, "Times New Roman", serif;
        font-size: 1.06rem;
        font-weight: 700;
        color: var(--ink);
        margin: 0 0 0.75rem 0;
        padding-bottom: 0.45rem;
        border-bottom: 1px solid var(--border);
        display: flex;
        justify-content: space-between;
        align-items: center;
    }
    .card-tag {
        font-family: "Courier New", Courier, monospace;
        font-size: 0.7rem;
        letter-spacing: 0.08em;
        text-transform: uppercase;
        color: var(--muted);
    }

    .empty-note {
        font-size: 0.88rem;
        color: var(--muted);
        background-color: var(--panel-alt);
        border: 1px dashed var(--border);
        border-radius: 4px;
        padding: 0.9rem 1rem;
        line-height: 1.5;
    }

    .policy-row {
        font-family: "Courier New", Courier, monospace;
        font-size: 0.86rem;
        line-height: 1.55;
        color: var(--ink);
        background-color: var(--panel-alt);
        border: 1px solid var(--border);
        border-left: 3px solid var(--accent);
        border-radius: 4px;
        padding: 0.7rem 0.9rem;
        margin-bottom: 0.6rem;
    }
    .policy-row-deny {
        border-left-color: var(--deny);
    }
    .policy-index {
        font-weight: 700;
        color: var(--accent);
        margin-right: 0.5rem;
    }
    .policy-row-deny .policy-index {
        color: var(--deny);
    }

    .qa-box {
        background-color: var(--panel-alt);
        border: 1px solid var(--border);
        border-radius: 4px;
        padding: 0.75rem 0.95rem;
        margin: 0.75rem 0;
    }
    .qa-label {
        font-family: "Courier New", Courier, monospace;
        font-size: 0.72rem;
        text-transform: uppercase;
        letter-spacing: 0.09em;
        color: var(--accent);
        margin-bottom: 0.45rem;
    }
    .qa-item {
        font-size: 0.84rem;
        line-height: 1.45;
        padding: 0.3rem 0;
        border-bottom: 1px solid #242d38;
    }
    .qa-item:last-child {
        border-bottom: none;
    }
    .qa-q {
        color: var(--muted);
    }
    .qa-a {
        color: var(--ink);
        font-weight: 600;
    }

    .stamp-card {
        background-color: var(--panel-alt);
        border: 1px solid var(--border);
        border-radius: 5px;
        padding: 1.15rem 1.25rem;
        margin-top: 0.95rem;
        display: flex;
        align-items: center;
        gap: 1.25rem;
    }
    .stamp-card-allow {
        border-color: var(--accent);
        background-color: var(--accent-soft);
    }
    .stamp-card-deny {
        border-color: var(--deny);
        background-color: var(--deny-soft);
    }
    .rubber-stamp {
        display: inline-block;
        font-family: Georgia, "Times New Roman", serif;
        font-size: 1.45rem;
        font-weight: 700;
        letter-spacing: 0.16em;
        text-transform: uppercase;
        padding: 0.35rem 0.95rem;
        transform: rotate(-3deg);
        border: 3px double currentColor;
        outline: 1px solid currentColor;
        outline-offset: -7px;
        flex-shrink: 0;
        user-select: none;
    }
    .stamp-allow {
        color: #4cc08e;
    }
    .stamp-deny {
        color: #f06a6a;
    }
    .stamp-details {
        font-family: "Courier New", Courier, monospace;
        font-size: 0.83rem;
        line-height: 1.5;
        color: var(--ink);
    }

    .stTextArea textarea, .stTextInput input {
        background-color: var(--panel-alt) !important;
        border: 1px solid var(--border) !important;
        border-radius: 4px !important;
        color: var(--ink) !important;
        font-family: "Courier New", Courier, monospace !important;
        font-size: 0.88rem !important;
    }
    .stTextArea textarea:focus, .stTextInput input:focus {
        border-color: var(--accent) !important;
        box-shadow: none !important;
    }
    .stButton > button {
        background-color: var(--accent) !important;
        color: #f2f5f3 !important;
        border: 1px solid var(--accent) !important;
        border-radius: 4px !important;
        font-weight: 600 !important;
        letter-spacing: 0.02em;
        padding: 0.45rem 1.2rem !important;
        box-shadow: none !important;
    }
    .stButton > button:hover {
        background-color: #257354 !important;
        border-color: #257354 !important;
    }
    [data-testid="stCodeBlock"] pre {
        background-color: var(--panel-alt) !important;
        border: 1px solid var(--border) !important;
        border-radius: 4px !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# Logo masthead
logo_html = (
    f'<img src="{LOGO_URI}" alt="ClarifyGuard logo" class="masthead-logo" />'
    if LOGO_URI
    else ""
)
st.markdown(
    f"""
    <div class="masthead">
        {logo_html}
        <div class="masthead-title">ClarifyGuard</div>
    </div>
    """,
    unsafe_allow_html=True,
)

# Error display
if st.session_state.error:
    st.error(st.session_state.error)

# ============================================================================
# Phase 1: Rule Input Screen
# ============================================================================
if st.session_state.mode == "input":
    st.markdown(
        '<div class="card-heading"><span>1. Choose Scenario</span>'
        '<span class="card-tag">Input</span></div>',
        unsafe_allow_html=True,
    )

    domain = st.text_input(
        "Domain",
        value="file_sharing",
        help="e.g. healthcare, finance, education. Affects the draft's vocabulary and rules."
    )
    requirement = st.text_area(
        "Requirement (plain English)",
        height=120,
        placeholder="Example: Only managers can delete files.",
    )

    if st.button("Draft with Ollama", type="primary") and requirement.strip():
        from clarifyguard.extract import draft
        try:
            with st.spinner("Drafting policy with Ollama..."):
                s = draft("R001", domain or "file_sharing", requirement)
            st.session_state.scenario = s
            st.session_state.probes = []  # Will be generated later
            st.session_state.anchors = []  # User will mark these
            st.session_state.anchor_marks = {}
            st.session_state.rule_edits = {}
            st.session_state.questions = []
            st.session_state.answers = []
            st.session_state.draft_error = None
            st.session_state.policy = s.base_policy
            # Check if scenario is unsupported
            if s.unsupported_reason:
                st.session_state.unsupported_reason = s.unsupported_reason
                st.session_state.mode = "unsupported"
                st.rerun()
            st.session_state.mode = "drafting"
            st.rerun()
        except Exception as e:
            st.session_state.draft_error = str(e)
            st.rerun()

    if st.session_state.draft_error:
        st.error(st.session_state.draft_error)
        st.button("Retry", type="secondary")

# ============================================================================
# Phase 0: Unsupported Requirement Screen
# ============================================================================
if st.session_state.mode == "unsupported":
    st.markdown(
        '<div class="card-heading"><span>⚠️ Unsupported Requirement</span>'
        '<span class="card-tag">Cannot Represent</span></div>',
        unsafe_allow_html=True,
    )
    reason = st.session_state.unsupported_reason
    original = st.session_state.scenario.original_text if st.session_state.scenario else "N/A"
    st.warning(f"This requirement cannot be represented in the rule format: {reason}")
    st.markdown(f"**Reason:** {reason}")
    st.markdown(f"**Original text:** {original}")
    st.info("Try rephrasing with conditions that can be checked (approval, time, etc.)")
    # Reset button
    if st.button("Reset"):
        for key in list(st.session_state.keys()):
            del st.session_state[key]
        st.rerun()

# ============================================================================
# Phase 1b: Anchor Marking Screen (after draft approval)
# ============================================================================
if st.session_state.mode == "drafting" and st.session_state.scenario:
    s = st.session_state.scenario

    st.markdown(
        '<div class="card-heading"><span>2. Drafted Policy</span>'
        '<span class="card-tag">Review</span></div>',
        unsafe_allow_html=True,
    )

    # Show the draft requirement
    st.markdown(f"**Requirement:** {s.original_text}")

    # Show starting rules as plain English sentences with dropdowns
    st.subheader("Starting Rules")
    st.markdown("Each rule controls access. Edit rule fields using the dropdowns below.")

    # Initialize rule_edits in session state if needed
    if "rule_edits" not in st.session_state:
        st.session_state.rule_edits = {}

    condition_options = list(dict.fromkeys(
        list(s.vocabulary.attributes)
        + [c for r in s.base_policy.rules for c in r.require]
    ))

    for idx, rule in enumerate(s.base_policy.rules, 1):
        # Build sentence representation of the rule
        sentence = _rule_sentence(rule)
        st.markdown(f"**Rule {idx}:** {sentence}")
        if not rule.enabled:
            st.caption("This rule is off until a clarifying question is answered.")

        # Dropdown editors for rule properties
        col1, col2, col3 = st.columns(3)
        with col1:
            new_effect = st.selectbox(
                f"Effect for Rule {idx}",
                options=["Allow", "Block"],
                index=0 if rule.effect == "allow" else 1,
                key=f"effect_{idx}"
            )
        with col2:
            new_roles = st.multiselect(
                f"Who for Rule {idx}",
                options=s.vocabulary.roles,
                default=rule.roles if "*" not in rule.roles else s.vocabulary.roles,
                key=f"roles_{idx}"
            )
        with col3:
            new_action = st.selectbox(
                f"Action for Rule {idx}",
                options=s.vocabulary.actions,
                index=s.vocabulary.actions.index(rule.actions[0]) if rule.actions else 0,
                key=f"action_{idx}"
            )

        col4, col5 = st.columns(2)
        with col4:
            new_resource = st.selectbox(
                f"File for Rule {idx}",
                options=s.vocabulary.resources,
                index=s.vocabulary.resources.index(rule.resource) if rule.resource in s.vocabulary.resources else 0,
                key=f"resource_{idx}"
            )
        with col5:
            if condition_options:
                new_conditions = st.multiselect(
                    f"Conditions for Rule {idx}",
                    options=condition_options,
                    default=[c for c in rule.require if c in condition_options],
                    format_func=_condition_label,
                    key=f"conditions_{idx}",
                )
            else:
                st.caption("No conditions in this sentence.")
                new_conditions = []

        # Store edits in session state
        st.session_state.rule_edits[idx - 1] = {
            "effect": new_effect,
            "roles": new_roles,
            "actions": [new_action],
            "resource": new_resource,
            "conditions": list(new_conditions),
        }

    # Generate probes from the sentence's own vocabulary (including outside-rule values)
    draft_policy = _policy_from_rule_edits(s, st.session_state.rule_edits)
    probes = list(generate_probes(s.vocabulary))
    probes = _select_display_probes(draft_policy, probes, limit=10)

    # Store probes in session state so clarification phase can use them
    st.session_state.probes = probes

    # Store anchors in session state
    if "anchor_marks" not in st.session_state:
        st.session_state.anchor_marks = {}

    # Show generated tests for anchor marking
    st.markdown(
        "---",
        unsafe_allow_html=True,
    )
    st.markdown(
        '<div class="card-heading"><span>Mark Test Requests</span>'
        '<span class="card-tag">Pick 3+</span></div>',
        unsafe_allow_html=True,
    )
    st.markdown("Mark at least 3 test requests. Must include at least one Allow and one Deny.")

    # Display probes as sentences with radio buttons (no IDs shown)
    for req_idx, req in enumerate(probes[:10]):  # Show up to 10 probes
        if req_idx not in st.session_state.anchor_marks:
            st.session_state.anchor_marks[req_idx] = None

        # Format the request as a plain English sentence (no JSON attrs)
        sentence = _request_sentence(req)

        # Display the sentence as visible markdown above the radio buttons
        st.markdown(f"- {sentence}")

        # Use radio for mutual exclusion - unselected starts with index=None
        current_val = st.session_state.anchor_marks.get(req_idx)
        val = st.radio(
            f"Mark as",
            options=["Allow", "Deny"],
            index=None if current_val is None else (0 if current_val == "Allow" else 1),
            key=f"anchor_{req_idx}",
            horizontal=True,
        )
        st.session_state.anchor_marks[req_idx] = val

    # Show ambiguities with plain English answers (from schema, no guessing)
    st.markdown(
        "---",
        unsafe_allow_html=True,
    )
    st.caption("Unclear points are asked after you approve.")

    for amb in []:
        st.markdown(f"**{amb.question}**")
        col1, col2 = st.columns(2)
        with col1:
            if st.button(amb.answer_true, key=f"amb_true_{amb.ambiguity_id}"):
                st.session_state.answers[amb.ambiguity_id] = True
                st.session_state.questions.append(amb.ambiguity_id)
                st.rerun()
        with col2:
            if st.button(amb.answer_false, key=f"amb_false_{amb.ambiguity_id}"):
                st.session_state.answers[amb.ambiguity_id] = False
                st.session_state.questions.append(amb.ambiguity_id)
                st.rerun()

    # Count how many anchors are marked
    allow_count = sum(1 for v in st.session_state.anchor_marks.values() if v == "Allow")
    deny_count = sum(1 for v in st.session_state.anchor_marks.values() if v == "Deny")
    marked_count = allow_count + deny_count

    validation_msg = ""
    if marked_count < 3:
        validation_msg = f"Mark at least 3 test requests. Currently marked: {marked_count}"
    elif allow_count == 0:
        validation_msg = f"Must mark at least one Allow. Currently: {deny_count} Deny marked."
    elif deny_count == 0:
        validation_msg = f"Must mark at least one Deny. Currently: {allow_count} Allow marked."

    if validation_msg:
        st.warning(validation_msg)
    else:
        # Check for disagreements between draft policy and user marks
        draft_policy = _policy_from_rule_edits(s, st.session_state.rule_edits)

        # Find disagreements
        anchors = []
        disagreements = []
        for req_idx, mark in st.session_state.anchor_marks.items():
            req = probes[req_idx]
            if mark is None:
                continue
            expected = "Allow" if mark == "Allow" else "Deny"
            anchors.append(Request(
                id=req.id, role=req.role, action=req.action,
                resource=req.resource, attrs=req.attrs, expected=expected
            ))
            result = evaluate(draft_policy, req)
            if result != expected:
                disagreements.append((req, mark, result))

        if disagreements:
            st.warning("The draft policy disagrees with your marks on:")
            for req, mark, result in disagreements:
                st.markdown(f"- **{mark}** {_request_sentence(req)} — draft says **{result}**")
            st.markdown("Please fix the rules above or change your marks before continuing.")
        else:
            if st.button("Approve Draft and Continue"):
                st.session_state.policy = draft_policy
                st.session_state.anchors = anchors
                st.session_state.probes = probes
                st.session_state.mode = "clarify"
                st.rerun()

# ============================================================================
# Phase 2: Clarification Flow
# ============================================================================
if st.session_state.mode == "clarify" and st.session_state.scenario:
    s = st.session_state.scenario
    policy = st.session_state.policy
    anchors = st.session_state.anchors

    # Show current policy
    st.markdown(
        '<div class="card-heading"><span>3. Current Policy</span>'
        '<span class="card-tag">Validating...</span></div>',
        unsafe_allow_html=True,
    )

    if not policy.rules:
        st.markdown(
            '<div class="empty-note">No rules in policy.</div>',
            unsafe_allow_html=True,
        )
    else:
        for idx, rule in enumerate(policy.rules, 1):
            cls = "policy-row policy-row-deny" if rule.effect == "deny" else "policy-row"
            sentence = _rule_sentence(rule)
            st.markdown(
                f'<div class="{cls}"><span class="policy-index">[{idx}]</span> {sentence}</div>',
                unsafe_allow_html=True,
            )

    # Check policy
    errors = check_policy(policy, anchors)

    # Rank ambiguities
    pending = [a for a in s.ambiguities if a.ambiguity_id not in st.session_state.questions]
    ranked, unverified = rank(s, policy, pending, st.session_state.probes, anchors)

    # Show ranking with scores
    st.markdown(
        '<div class="card-heading"><span>4. Rank Ambiguities</span>'
        '<span class="card-tag">Impact Score</span></div>',
        unsafe_allow_html=True,
    )

    if not ranked:
        st.info("No remaining ambiguities.")
    else:
        st.markdown("**Ranked by impact on policy decisions:**")
        for i, r in enumerate(ranked):
            score_val = f"{r.score:.2f}" if r.score is not None else "not scored"
            st.markdown(f"{i+1}. {r.amb.question} — Score: {score_val}")

    # Show unverified ambiguities
    if unverified:
        st.warning(f"Unverified ambiguities: {len(unverified)}")
        for r in unverified:
            st.markdown(f"- {r.amb.question} One of the answers would contradict your marks.")

    # Ask question if we have ones left (up to 5 questions)
    need_review = False
    questions_answered = len(st.session_state.questions)

    if ranked and questions_answered < 5:
        top = ranked[0]
        if top.score == 0:
            st.success("Top ambiguity has no impact — no further changes needed.")
            need_review = bool(errors or unverified)
        else:
            amb = top.amb
            v1, v2 = amb.possible_values

            st.markdown(
                '<div class="card-heading"><span>5. Clarify</span>'
                '<span class="card-tag">Question</span></div>',
                unsafe_allow_html=True,
            )

            st.markdown(f"**Question:** {amb.question}")

            col1, col2 = st.columns(2)
            with col1:
                if st.button(amb.answer_true, type="secondary", key=f"choice1_{amb.ambiguity_id}"):
                    policy = set_field(policy, amb.policy_path, v1)
                    st.session_state.policy = policy
                    st.session_state.questions.append(amb.ambiguity_id)
                    st.session_state.answers.append(v1)
                    st.rerun()
            with col2:
                if st.button(amb.answer_false, type="secondary", key=f"choice2_{amb.ambiguity_id}"):
                    policy = set_field(policy, amb.policy_path, v2)
                    st.session_state.policy = policy
                    st.session_state.questions.append(amb.ambiguity_id)
                    st.session_state.answers.append(v2)
                    st.rerun()

    # Check if we should stop
    if questions_answered >= 5:
        st.info("Reached 5 questions limit.")

    # Check for unresolved high-impact ambiguities
    ranked_now, _ = rank(s, policy, s.ambiguities, st.session_state.probes, anchors)
    for r in ranked_now[:5]:
        if r.score and r.score > 0 and r.amb.ambiguity_id not in st.session_state.questions:
            need_review = True
            break

    # Needs human review: errors OR unverified OR unresolved high-impact
    if errors or unverified or need_review:
        details = []
        if errors:
            details.append("The rules disagree with some of your marks")
        if unverified:
            details.append(f"Unverified ambiguities: {len(unverified)}")
        if need_review:
            details.append("Unresolved ambiguities with impact remain")

        details_text = "; ".join(details[:2]) if details else "Review needed"
        st.markdown(
            f'<div class="stamp-card stamp-card-deny"><div class="rubber-stamp stamp-deny">Needs Review</div>'
            f'<div class="stamp-details">{details_text}</div></div>',
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            f'<div class="stamp-card stamp-card-allow"><div class="rubber-stamp stamp-allow">Validated</div>'
            f'<div class="stamp-details">Policy passes all checks</div></div>',
            unsafe_allow_html=True,
        )

# ============================================================================
# Phase 3: Access Checker
# ============================================================================
if st.session_state.mode == "clarify" and st.session_state.policy:
    # Check if scenario is unsupported
    if s.unsupported_reason:
        st.markdown(
            '<div class="card-heading"><span>Access Checker</span>'
            '<span class="card-tag">Unsupported</span></div>',
            unsafe_allow_html=True,
        )
        st.warning(f"This requirement cannot be represented in the rule format: {s.unsupported_reason}")
        # Reset button
        if st.button("Reset"):
            for key in list(st.session_state.keys()):
                del st.session_state[key]
            st.rerun()
        st.stop()

    if not (errors or unverified or need_review) or questions_answered == 0:
        st.markdown(
            '<div class="card-heading"><span>Access Checker</span>'
            '<span class="card-tag">Evaluate</span></div>',
            unsafe_allow_html=True,
        )

        col1, col2, col3 = st.columns(3)
        with col1:
            role = st.selectbox("Role", options=s.vocabulary.roles, key="checker_role_input")
        with col2:
            action = st.selectbox("Action", options=s.vocabulary.actions, key="checker_action_input")
        with col3:
            resource = st.selectbox("File", options=s.vocabulary.resources, key="checker_resource_input")

        # Build condition widgets for whatever conditions the sentence has
        attrs = {}
        for attr in s.vocabulary.attributes:
            key = f"checker_{attr}_input"
            choice = st.radio(
                f"{_condition_label(attr)}?",
                options=["Yes", "No"],
                index=0,
                key=key,
                horizontal=True,
            )
            attrs[attr] = choice == "Yes"

        test_req = Request(
            id="test",
            role=role,
            action=action,
            resource=resource,
            attrs=attrs,
        )
        result = evaluate(st.session_state.policy, test_req)

        if result == "Allow":
            card_cls = "stamp-card stamp-card-allow"
            stamp_cls = "rubber-stamp stamp-allow"
        else:
            card_cls = "stamp-card stamp-card-deny"
            stamp_cls = "rubber-stamp stamp-deny"

        cond_text = (
            " / ".join(
                f"{_condition_label(k)}: {'Yes' if v else 'No'}"
                for k, v in attrs.items()
            )
            if attrs else "no conditions"
        )
        st.markdown(
            f'<div class="{card_cls}"><div class="{stamp_cls}">{result}</div>'
            f'<div class="stamp-details">Checked: {role} / {action} / {resource} / {cond_text}</div></div>',
            unsafe_allow_html=True,
        )

        # Reset button
        if st.button("Reset"):
            for key in list(st.session_state.keys()):
                del st.session_state[key]
            st.rerun()

"""ClarifyGuard — File-sharing policy and access check."""

import base64
import json
from pathlib import Path

import streamlit as st

from title_card import show_title_card

# Import core modules - do NOT import from old_ui
from clarifyguard.experiment import load
from clarifyguard.clarify import rank, set_field
from clarifyguard.impact import check_policy, generate_probes, score
from clarifyguard.evaluator import evaluate
from clarifyguard.schemas import Policy, Request, Ambiguity

ASSETS_DIR = Path(__file__).parent / "assets"
LOGO_PATH = ASSETS_DIR / "logo.webp"


def _image_data_uri(path: Path, mime: str) -> str:
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _format_ambiguity_answer(ambiguity: Ambiguity, value: bool) -> str:
    """Format an ambiguity's boolean value as a plain English answer.

    Each ambiguity gets its own two plain English answers based on:
    - The question text
    - The possible boolean values
    - The context from the policy
    """
    question = ambiguity.question.lower()

    # Match question type and generate appropriate plain English answers
    if "deny" in question or "block" in question or "forbid" in question:
        return "Yes, deny access" if value else "No, allow access"
    elif "outside" in question or "external" in question or "outside the company" in question:
        if value:
            return "Yes, deny sharing outside" if "deny" in question or "block" in question else "Yes, treat as outside"
        else:
            return "No, allow sharing outside" if "deny" in question or "block" in question else "No, treat as inside"
    elif "contractor" in question or "guest" in question or "third party" in question:
        return "Yes, treat as outside" if value else "No, treat as inside"
    elif "emergency" in question or "urgent" in question or "emergency access" in question:
        return "Yes, allowed in emergencies" if value else "No, not in emergencies"
    elif "approval" in question or "approved" in question:
        return "Yes, require approval" if value else "No, no approval needed"
    elif "permission" in question or "allowed" in question or "permit" in question:
        return "Yes, this permission is allowed" if value else "No, this permission is not allowed"
    elif "assigned" in question or "assignment" in question:
        return "Yes, limit to assigned patients" if value else "No, not limited by assignment"
    elif "on duty" in question or "duty" in question:
        return "Yes, doctor must be on duty" if value else "No, duty status doesn't matter"
    elif "confidential" in question:
        return "Yes, require approval for confidential" if value else "No, confidential doesn't need approval"
    elif "must" in question or "required" in question or "necessary" in question:
        return "Yes, required" if value else "No, not required"
    elif "should" in question or "restricted" in question or "limited" in question:
        return "Yes, restricted" if value else "No, not restricted"
    elif "all" in question or "any" in question or "everybody" in question:
        return "Yes, allow all" if value else "No, have restrictions"
    else:
        # Generic interpretation based on boolean value
        if value:
            return "Yes, apply this setting"
        else:
            return "No, don't apply this setting"


def _request_summary(req: Request) -> str:
    """Format a request as a human-readable summary."""
    # Determine if request is "inside" or "outside" based on role
    # This is a simplification - the actual determination depends on context
    attrs_str = json.dumps(req.attrs) if req.attrs else "{}"
    return f"`{req.role}` → `{req.action}` `{req.resource}` with attrs: {attrs_str}"


LOGO_URI = _image_data_uri(LOGO_PATH, "image/webp") if LOGO_PATH.exists() else ""

st.set_page_config(
    page_title="ClarifyGuard",
    page_icon=str(LOGO_PATH) if LOGO_PATH.exists() else None,
    layout="wide",
)
show_title_card()

# Session state initialization
defaults = {
    "mode": "input",  # input, drafting, clarify, done
    "scenario": None,
    "probes": [],
    "anchors": [],
    "policy": None,
    "questions": [],
    "answers": [],
    "error": None,
    "draft_error": None,
    "anchor_marks": {},  # req_id -> "Allow" or "Deny"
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

    st.radio(
        "Input type",
        options=["New Rule"],
        index=0,
        horizontal=False,
        key="input_type",
        label_visibility="collapsed"
    )
    # Removed "Load Saved Scenario" option per your request

    domain = st.text_input(
        "Domain",
        value="file_sharing",
        help="e.g. healthcare, finance, education. Affects the draft's vocabulary and rules."
    )
    requirement = st.text_area(
        "Requirement (plain English)",
        height=120,
        placeholder="Example: Do not allow sharing PDFs outside the company without approval.",
    )

    if st.button("Draft with Ollama", type="primary") and requirement.strip():
        from clarifyguard.extract import draft
        try:
            with st.spinner("Drafting policy with Ollama..."):
                s = draft("R999", domain or "file_sharing", requirement)
            st.session_state.scenario = s
            st.session_state.probes = []  # Will be generated later
            st.session_state.anchors = []  # User will mark these
            st.session_state.anchor_marks = {}
            st.session_state.questions = []
            st.session_state.answers = []
            st.session_state.draft_error = None
            st.session_state.policy = s.base_policy
            st.session_state.mode = "drafting"
            st.rerun()
        except Exception as e:
            st.session_state.draft_error = str(e)
            st.rerun()

    if st.session_state.draft_error:
        st.error(f"Draft error: {st.session_state.draft_error}")
        st.button("Retry", type="secondary")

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

    # Show starting rules in plain English
    st.subheader("Starting Rules")
    for idx, rule in enumerate(s.base_policy.rules, 1):
        effect = rule.effect.upper()
        roles = ", ".join(rule.roles)
        actions = ", ".join(rule.actions)
        resource = rule.resource
        attrs = ", ".join(f"{k}={v}" for k, v in rule.require.items()) if rule.require else "none"
        enabled = "enabled" if rule.enabled else "disabled"
        st.markdown(
            f"- Rule {idx}: **{effect}** {actions} on {resource} (roles: {roles}, attrs: {attrs}) - {enabled}"
        )

        # Show plain English translation of the rule
        if rule.effect == "deny":
            if rule.resource == "*":
                st.markdown(f"  *(Deny {actions} for roles {roles})*")
            else:
                st.markdown(f"  *(Deny {actions} on {rule.resource} for roles {roles})*")
        else:
            st.markdown(f"  *(Allow {actions} on {resource} for roles {roles} with required attributes)*")

    # Generate probes for display - ensure at least 5 meaningful ones
    probes = list(generate_probes(s.vocabulary))

    # If too few probes, expand vocabulary and regenerate
    if len(probes) < 5:
        # Add more test cases by expanding vocabulary
        extended_vocab = s.vocabulary.model_copy()
        if 'approved' not in extended_vocab.attributes:
            extended_vocab.attributes.append('approved')
        if 'confidential' not in extended_vocab.attributes:
            extended_vocab.attributes.append('confidential')
        probes = list(generate_probes(extended_vocab))

    # Store anchors in session state
    if "anchor_marks" not in st.session_state:
        st.session_state.anchor_marks = {}

    # Show generated tests for anchor marking
    st.markdown(
        "---",
        unsafe_allow_html=True,
    )
    st.markdown(
        '<div class="card-heading"><span>Mark Test Requests as Anchor Probes</span>'
        '<span class="card-tag">Pick 3+</span></div>',
        unsafe_allow_html=True,
    )
    st.markdown("Select at least 3 test requests. Must include at least one Allow and one Deny.")

    # Display probes as radio buttons with full request summaries
    for req in probes[:10]:  # Show up to 10 probes
        key = req.id
        if key not in st.session_state.anchor_marks:
            st.session_state.anchor_marks[key] = None

        # Format the request with clear summary
        attrs_str = json.dumps(req.attrs) if req.attrs else "{}"
        label = _request_summary(req)

        # Use radio for mutual exclusion
        current_val = st.session_state.anchor_marks.get(key)
        val = st.radio(
            f"{req.id}: {label}",
            options=[None, "Allow", "Deny"],
            index=[None, "Allow", "Deny"].index(current_val if current_val else None),
            key=f"anchor_{key}",
            label_visibility="collapsed"
        )
        st.session_state.anchor_marks[key] = val

    # Show ambiguities with plain English answers
    st.markdown(
        "---",
        unsafe_allow_html=True,
    )
    st.subheader("Unclear Points to Resolve")

    for amb in s.ambiguities:
        v1, v2 = amb.possible_values

        # Create plain English descriptions using Ambiguity object
        desc1 = _format_ambiguity_answer(amb, v1)
        desc2 = _format_ambiguity_answer(amb, v2)

        st.markdown(f"""
        **{amb.question}**
        - 1) {desc1}
        - 2) {desc2}
        """)

    # Count how many anchors are marked, with validation for At least one Allow and one Deny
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

    if not validation_msg:
        if st.button("Approve Draft and Continue"):
            # Build anchors from marked requests
            anchors = []
            for req_id, mark in st.session_state.anchor_marks.items():
                if mark in ("Allow", "Deny"):
                    req = next((r for r in probes if r.id == req_id), None)
                    if req:
                        expected = "Allow" if mark == "Allow" else "Deny"
                        anchors.append(Request(id=req_id, role=req.role, action=req.action,
                                              resource=req.resource, attrs=req.attrs, expected=expected))

            st.session_state.anchors = anchors
            st.session_state.probes = probes
            st.session_state.mode = "clarify"
            st.rerun()
    else:
        st.warning(validation_msg)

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
            action = rule.effect.upper()
            files = ", ".join(rule.actions)
            resource = rule.resource
            roles = ", ".join(rule.roles)
            attrs = f" ({', '.join(f'{k}={v}' for k, v in rule.require.items())})" if rule.require else ""
            st.markdown(
                f'<div class="{cls}"><span class="policy-index">[{idx}]</span> '
                f'{action} {files} on {resource} (roles: {roles}){attrs}</div>',
                unsafe_allow_html=True,
            )

    # Check policy
    errors = check_policy(policy, anchors)

    # Rank ambiguities
    ranked, unverified = rank(s, policy, s.ambiguities, st.session_state.probes, anchors)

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
            score_val = f"{r.score:.2f}" if r.score is not None else "N/A"
            st.markdown(f"{i+1}. {r.amb.question} — Score: {score_val}")

    # Show unverified ambiguities
    if unverified:
        st.warning(f"Unverified ambiguities (cannot score): {len(unverified)}")
        for r in unverified:
            st.markdown(f"- {r.amb.question}: {r.reason}")

    # Ask question if we have ones left (up to 5 questions)
    need_review = False
    questions_answered = len(st.session_state.questions)

    if ranked and questions_answered < 5:
        top = ranked[0]
        if top.score == 0:
            st.success("Top ambiguity has score 0 - no further changes needed.")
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
                if st.button("Choice 1: Apply", type="secondary", key=f"choice1_{amb.ambiguity_id}"):
                    policy = set_field(policy, amb.policy_path, v1)
                    st.session_state.policy = policy
                    st.session_state.questions.append(amb.ambiguity_id)
                    st.session_state.answers.append(v1)
                    st.rerun()
            with col2:
                if st.button("Choice 2: Apply", type="secondary", key=f"choice2_{amb.ambiguity_id}"):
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
            details.extend([f"Error: {e}" for e in errors])
        if unverified:
            details.append(f"Unverified ambiguities: {len(unverified)}")
        if need_review:
            details.append("Unresolved ambiguities with positive impact remain")

        details_text = "; ".join(details[:2]) if details else "Review needed"
        st.markdown(
            f'<div class="stamp-card stamp-card-deny"><div class="rubber-stamp stamp-deny">Needs_Human_Review</div>'
            f'<div class="stamp-details">{details_text}</div></div>',
            unsafe_allow_html=True,
        )
    elif questions_answered > 0:
        st.markdown(
            '<div class="stamp-card stamp-card-allow"><div class="rubber-stamp stamp-allow">VALIDATED</div>'
            '<div class="stamp-details">Policy passes all anchor checks</div></div>',
            unsafe_allow_html=True,
        )

# ============================================================================
# Phase 3: Access Checker
# ============================================================================
if st.session_state.mode == "clarify" and st.session_state.policy:
    if not (errors or unverified or need_review) or questions_answered == 0:
        st.markdown(
            '<div class="card-heading"><span>Access Checker</span>'
            '<span class="card-tag">Evaluate</span></div>',
            unsafe_allow_html=True,
        )

        role = st.text_input("Role", value="student", key="checker_role_input")
        action = st.text_input("Action", value="read", key="checker_action_input")
        resource = st.text_input("Resource", value="document.pdf", key="checker_resource_input")

        attrs_input = st.text_area(
            "Attributes (JSON, e.g. {\"approved\": true})",
            value="{}",
            key="checker_attrs_input",
            height=80
        )

        try:
            attrs = json.loads(attrs_input)
            test_req = Request(
                id="test",
                role=role,
                action=action,
                resource=resource,
                attrs=attrs
            )
            result = evaluate(st.session_state.policy, test_req)

            if result == "Allow":
                card_cls = "stamp-card stamp-card-allow"
                stamp_cls = "rubber-stamp stamp-allow"
            else:
                card_cls = "stamp-card stamp-card-deny"
                stamp_cls = "rubber-stamp stamp-deny"

            st.markdown(
                f'<div class="{card_cls}"><div class="{stamp_cls}">{result}</div>'
                f'<div class="stamp-details">Checked: {role} / {action} / {resource} / {json.dumps(attrs)}</div></div>',
                unsafe_allow_html=True,
            )
        except json.JSONDecodeError:
            st.error("Invalid JSON in attributes")

        # Reset button
        if st.button("Reset"):
            for key in list(st.session_state.keys()):
                del st.session_state[key]
            st.rerun()
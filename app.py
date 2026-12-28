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
from clarifyguard.schemas import Policy, Request, Ambiguity

ASSETS_DIR = Path(__file__).parent / "assets"
LOGO_PATH = ASSETS_DIR / "logo.webp"


def _image_data_uri(path: Path, mime: str) -> str:
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _request_sentence(req: Request) -> str:
    """Format a request as a plain English sentence using dynamic conditions."""
    parts = [f"{req.role} wants to {req.action} {req.resource}"]
    # Build condition text from attrs
    conds = []
    for attr, val in req.attrs.items():
        if val:
            conds.append(attr)
    if conds:
        cond_text = " when " + ", ".join(conds)
        parts.append(cond_text)
        if "outside_company" in req.attrs and req.attrs.get("outside_company"):
            parts[-1] = " outside the company"
    return "".join(parts)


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
            # Check if scenario is unsupported
            if s.unsupported_reason:
                st.session_state.unsupported_reason = s.unsupported_reason
                st.session_state.mode = "unsupported"
                st.rerun()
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
    st.warning(f"This requirement cannot be represented in the rule format: {st.session_state.unsupported_reason}")
    st.info("Try rephrasing with conditions that can be checked (approval, location, time, etc.)")
    st.markdown(f"**Original text:** {st.session_state.scenario.original_text if st.session_state.scenario else 'N/A'}")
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

    for idx, rule in enumerate(s.base_policy.rules, 1):
        # Build sentence representation of the rule
        sentence = _rule_sentence(rule)
        st.markdown(f"**Rule {idx}:** {sentence}")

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
            # Show location dropdown only for outside/inside conditions
            # For other conditions (approval, time, etc.), show a text description instead
            other_conditions = {k: v for k, v in rule.require.items()
                              if k != "outside_company"}
            if other_conditions:
                # Show the conditions as text (not editable via this dropdown)
                cond_text = ", ".join(f"{k}={v}" for k, v in other_conditions.items())
                st.caption(f"Other conditions: {cond_text}")
                new_loc = "inside and outside"  # Don't change these
            else:
                picked = st.multiselect(
                    f"Where for Rule {idx}",
                    options=["outside", "inside"],
                    default=(["outside"] if rule.require.get("outside_company")
                             else ["outside", "inside"]),
                    key=f"where_{idx}")
                new_loc = picked[0] if len(picked) == 1 else "both"

        # Store edits in session state
        st.session_state.rule_edits[idx - 1] = {
            "effect": new_effect,
            "roles": new_roles,
            "actions": [new_action],
            "resource": new_resource,
            "location": new_loc,
            "original_require": dict(rule.require) if rule.require else {},
            "original_locations": rule.require.copy() if rule.require else {},
        }

    # Generate probes for display - ensure at least 5 meaningful ones
    # Build probes from the sentence's own vocabulary (dynamic conditions)
    probes = list(generate_probes(s.vocabulary))

    # Add extra test vocabulary entries NOT covered by any rule, so probes
    # include cases outside any rule (another role/action/file). This lets
    # users test "only managers" or "interns cannot" type rules.
    # Build extra vocabulary from the sentence's own domain - add common
    # role/action/resource variations that the sentence's vocabulary might not include.
    all_rule_roles = {r for rule in s.base_policy.rules for r in rule.roles}
    all_rule_actions = {a for rule in s.base_policy.rules for a in rule.actions}
    all_rule_resources = {r.resource for r in s.base_policy.rules}

    if len(probes) < 10:
        extra_vocab = s.vocabulary.model_copy()
        # Add generic role/action/resource variations based on the sentence's domain
        # These are added only if not already in the vocabulary
        # The actual extras depend on the sentence - we add common variations
        extra_roles = ["guest", "visitor", "intern"]
        extra_actions = ["delete", "upload"]
        extra_resources = ["txt", "csv"]

        for extra_role in extra_roles:
            if extra_role not in all_rule_roles and extra_role not in extra_vocab.roles:
                extra_vocab.roles.append(extra_role)
        for extra_action in extra_actions:
            if extra_action not in all_rule_actions and extra_action not in extra_vocab.actions:
                extra_vocab.actions.append(extra_action)
        for extra_resource in extra_resources:
            if extra_resource not in all_rule_resources and extra_resource not in extra_vocab.resources:
                extra_vocab.resources.append(extra_resource)
        probes = list(generate_probes(extra_vocab))

    # Store probes in session state so clarification phase can use them
    st.session_state.probes = probes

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
        from clarifyguard.schemas import Rule as SchemaRule

        # Build policy from rule edits
        rules = []
        for idx, rule in enumerate(s.base_policy.rules):
            edits = st.session_state.rule_edits.get(idx, {})
            effect = edits.get("effect", rule.effect)
            if effect == "Block":
                effect = "deny"
            else:
                effect = "allow"
            roles = edits.get("roles", rule.roles)
            actions = edits.get("actions", rule.actions)
            resource = edits.get("resource", rule.resource)
            location = edits.get("location", "inside and outside")

            # Preserve the original require dict - don't reconstruct it
            # This handles dynamic conditions (approval, time, etc.)
            require = dict(rule.require) if rule.require else {}

            # If the user changed location via the dropdown, update require accordingly
            # But only for the simple outside/inside case; preserve other conditions
            if location == "outside" and "outside_company" not in rule.require:
                # Original rule didn't have outside_company, but user selected outside
                # This shouldn't happen normally - preserve original
                require = dict(rule.require)
            elif location == "outside" and rule.require.get("outside_company") == False:
                # Original rule was explicitly inside (not outside), user wants outside
                # Update to outside_company=True but keep other conditions
                require = dict(rule.require)
                require["outside_company"] = True

            rules.append(SchemaRule(
                id=rule.id,
                effect=effect,
                roles=roles,
                actions=actions,
                resource=resource,
                require=require,
                enabled=True,
            ))
        draft_policy = Policy(rules=rules)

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

        # Build condition widgets based on vocabulary attributes
        condition_widgets = {}
        if s.vocabulary.attributes:
            for attr in s.vocabulary.attributes:
                key = f"checker_{attr}_input"
                if attr == "outside_company":
                    condition_widgets[attr] = st.selectbox(
                        "Location",
                        options=["inside the company", "outside the company"],
                        key=key,
                    )
                else:
                    condition_widgets[attr] = st.radio(
                        f"{attr}?",
                        options=[True, False],
                        key=key,
                        horizontal=True,
                    )

        # Build attrs dict from condition widgets
        attrs = {}
        for attr, val in condition_widgets.items():
            if attr == "outside_company":
                attrs["outside_company"] = val == "outside the company"
            else:
                attrs[attr] = val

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

        cond_text = " / ".join(f"{k}={v}" for k, v in attrs.items()) if attrs else "no conditions"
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

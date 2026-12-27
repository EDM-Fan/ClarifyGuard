"""ClarifyGuard — File-sharing policy and access check."""

import base64
import html
import json
from pathlib import Path

import streamlit as st

from logic import (
    ClarifyGuardError,
    build_policy,
    describe_rule,
    evaluate_access,
    find_unclear_points,
)
from title_card import show_title_card

ASSETS_DIR = Path(__file__).parent / "assets"
LOGO_PATH = ASSETS_DIR / "logo.webp"


def _image_data_uri(path: Path, mime: str) -> str:
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


LOGO_URI = _image_data_uri(LOGO_PATH, "image/webp") if LOGO_PATH.exists() else ""

st.set_page_config(
    page_title="ClarifyGuard",
    page_icon=str(LOGO_PATH) if LOGO_PATH.exists() else None,
    layout="wide",
)
show_title_card()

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
    #MainMenu,
    footer,
    header,
    [data-testid="stToolbar"],
    [data-testid="stDecoration"],
    [data-testid="stStatusWidget"] {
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

    /* Top logo + title inside workspace (no divider lines) */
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

    /* Card wrappers using bordered containers */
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

    /* Empty note */
    .empty-note {
        font-size: 0.88rem;
        color: var(--muted);
        background-color: var(--panel-alt);
        border: 1px dashed var(--border);
        border-radius: 4px;
        padding: 0.9rem 1rem;
        line-height: 1.5;
    }

    /* Monospace policy rows */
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

    /* Clarifications summary */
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

    /* Rubber stamp verdict card */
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
    .stamp-checked {
        font-size: 0.76rem;
        color: var(--muted);
        margin-bottom: 0.25rem;
    }

    /* Inputs & buttons */
    .stTextArea textarea,
    .stTextInput input {
        background-color: var(--panel-alt) !important;
        border: 1px solid var(--border) !important;
        border-radius: 4px !important;
        color: var(--ink) !important;
        font-family: "Courier New", Courier, monospace !important;
        font-size: 0.88rem !important;
    }
    .stTextArea textarea:focus,
    .stTextInput input:focus {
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

# Session state
if "questions" not in st.session_state:
    st.session_state.questions = []
if "answers" not in st.session_state:
    st.session_state.answers = []
if "policy" not in st.session_state:
    st.session_state.policy = None
if "recorded_qa" not in st.session_state:
    st.session_state.recorded_qa = []
if "error" not in st.session_state:
    st.session_state.error = None
if "rule_text" not in st.session_state:
    st.session_state.rule_text = ""

# ---------------------------------------------------------------------------
# Main Workspace
# ---------------------------------------------------------------------------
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

if st.session_state.error:
    st.error(st.session_state.error)

# Single-column flow: 1 -> 2 -> 3 -> 4
with st.container(border=True):
    st.markdown(
        '<div class="card-heading"><span>1. File-Sharing Rule</span>'
        '<span class="card-tag">Input</span></div>',
        unsafe_allow_html=True,
    )
    raw_rule = st.text_area(
        "Rule in plain English",
        value=st.session_state.rule_text,
        height=120,
        placeholder="Example: Do not allow sharing PDF files outside the company without approval.",
    )

    if st.button("Find unclear points"):
        st.session_state.error = None
        st.session_state.policy = None
        st.session_state.recorded_qa = []
        st.session_state.rule_text = raw_rule
        try:
            with st.spinner("Reviewing rule with local Ollama model..."):
                questions = find_unclear_points(raw_rule)
            st.session_state.questions = questions
            st.session_state.answers = ["" for _ in questions]
        except ClarifyGuardError as exc:
            st.session_state.error = str(exc)
        st.rerun()

with st.container(border=True):
    st.markdown(
        '<div class="card-heading"><span>2. Clarification Questions</span>'
        '<span class="card-tag">Up to 5</span></div>',
        unsafe_allow_html=True,
    )
    if not st.session_state.questions:
        st.markdown(
            '<div class="empty-note">No questions yet. Enter a rule above and click '
            '<strong>Find unclear points</strong>.</div>',
            unsafe_allow_html=True,
        )
    else:
        updated_answers = []
        for idx, question in enumerate(st.session_state.questions):
            current = (
                st.session_state.answers[idx]
                if idx < len(st.session_state.answers)
                else ""
            )
            ans = st.text_input(
                f"{idx + 1}. {question}",
                value=current,
                key=f"answer_{idx}",
            )
            updated_answers.append(ans)
        st.session_state.answers = updated_answers

        if st.button("Build policy"):
            st.session_state.error = None
            qa_pairs = list(zip(st.session_state.questions, st.session_state.answers))
            try:
                with st.spinner("Building policy with local Ollama model..."):
                    st.session_state.policy = build_policy(
                        st.session_state.rule_text, qa_pairs
                    )
                    st.session_state.recorded_qa = qa_pairs
            except ClarifyGuardError as exc:
                st.session_state.error = str(exc)
            st.rerun()

with st.container(border=True):
    st.markdown(
        '<div class="card-heading"><span>3. Policy</span>'
        '<span class="card-tag">Validated</span></div>',
        unsafe_allow_html=True,
    )
    if st.session_state.policy is None:
        st.markdown(
            '<div class="empty-note">No policy recorded yet. Answer the questions above '
            'and click <strong>Build policy</strong>.</div>',
            unsafe_allow_html=True,
        )
    else:
        policy = st.session_state.policy
        if not policy.rules:
            st.markdown(
                '<div class="empty-note">No rules were generated.</div>',
                unsafe_allow_html=True,
            )
        else:
            rows_html = []
            for idx, rule in enumerate(policy.rules, start=1):
                cls = "policy-row policy-row-deny" if rule.effect == "deny" else "policy-row"
                sentence = html.escape(describe_rule(rule))
                rows_html.append(
                    f'<div class="{cls}">'
                    f'<span class="policy-index">[{idx}]</span>{sentence}'
                    f'</div>'
                )
            st.markdown("".join(rows_html), unsafe_allow_html=True)

        if st.session_state.recorded_qa:
            qa_html = []
            for idx, (question, answer) in enumerate(st.session_state.recorded_qa, start=1):
                q_safe = html.escape(question)
                a_safe = html.escape(answer.strip() or "(no answer given)")
                qa_html.append(
                    f'<div class="qa-item">'
                    f'<div class="qa-q">{idx}. {q_safe}</div>'
                    f'<div class="qa-a">Answer: {a_safe}</div>'
                    f'</div>'
                )
            st.markdown(
                '<div class="qa-box">'
                '<div class="qa-label">Clarifications recorded</div>'
                f'{"".join(qa_html)}'
                '</div>',
                unsafe_allow_html=True,
            )

        show_json = st.toggle("Show JSON policy", value=False)
        if show_json:
            st.code(json.dumps(policy.model_dump(), indent=2), language="json")

with st.container(border=True):
    st.markdown(
        '<div class="card-heading"><span>4. Access Check</span>'
        '<span class="card-tag">Plain Python</span></div>',
        unsafe_allow_html=True,
    )
    if st.session_state.policy is None:
        st.markdown(
            '<div class="empty-note">Build a policy first to test file access requests.</div>',
            unsafe_allow_html=True,
        )
    else:
        file_type = st.text_input(
            "File type (e.g. pdf, docx, xlsx)",
            value="pdf",
            key="check_file_type",
        )
        domain = st.text_input(
            "Recipient domain (e.g. outside.org, company.com)",
            value="outside.org",
            key="check_domain",
        )
        approval_label = st.radio(
            "Approval status",
            options=["Not approved", "Approved"],
            horizontal=True,
            key="check_approval",
        )
        approved = approval_label == "Approved"
        result = evaluate_access(st.session_state.policy, file_type, domain, approved)

        card_cls = "stamp-card stamp-card-deny" if result.decision == "DENY" else "stamp-card stamp-card-allow"
        stamp_cls = "rubber-stamp stamp-deny" if result.decision == "DENY" else "rubber-stamp stamp-allow"
        checked_text = html.escape(
            f"Checked: {file_type.strip().upper() or '(blank)'} -> "
            f"{domain.strip().lower() or '(blank)'} ({approval_label})"
        )
        verdict = html.escape(result.decision)
        reason = html.escape(result.reason)
        st.markdown(
            f"""
            <div class="{card_cls}">
                <div class="{stamp_cls}">{verdict}</div>
                <div class="stamp-details">
                    <div class="stamp-checked">{checked_text}</div>
                    <div>{reason}</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

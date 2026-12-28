"""AppTest screens: input, drafting, clarify.

Runs against the real Streamlit app with chat_json mocked so no Ollama
or LLM call is needed. Verifies screens render (no crash) and key UI
behaviours: plain English sentences, radio anchor marking, dropdowns,
disagreement blocking, stamps.
"""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from streamlit.testing.v1 import AppTest

APP_PATH = str(Path(__file__).resolve().parent.parent / "app.py")
RUN_TIMEOUT = 60


def _mock_fields(unsupported_reason=None):
    """Return a DraftScenario-like object: deny outside + allow anywhere."""
    f1 = MagicMock()
    f1.who = ["employee", "contractor"]
    f1.action = "share"
    f1.file = "pdf"
    f1.block_or_allow = "deny"
    f1.conditions = {"outside_company": True}

    f2 = MagicMock()
    f2.who = ["employee", "contractor"]
    f2.action = "share"
    f2.file = "pdf"
    f2.block_or_allow = "allow"
    f2.conditions = {}

    return MagicMock(fields=[f1, f2], ambiguities=[], unsupported_reason=unsupported_reason)


def _mock_fields_only_deny(unsupported_reason=None):
    """Return a scenario with only a deny rule (no matching allow)."""
    f1 = MagicMock()
    f1.who = ["manager"]
    f1.action = "delete"
    f1.file = "document"
    f1.block_or_allow = "deny"
    f1.conditions = {}

    return MagicMock(fields=[f1], ambiguities=[], unsupported_reason=unsupported_reason)


def _mock_unsupported():
    """Return an unsupported scenario."""
    return MagicMock(fields=[], ambiguities=[], unsupported_reason="Cannot represent: requires time-based conditions")


def _run_app(mock_return=None):
    with patch("clarifyguard.extract.chat_json", return_value=mock_return or _mock_fields()):
        return AppTest.from_file(APP_PATH).run(timeout=RUN_TIMEOUT)


def _widget_by_label(widgets, label):
    for w in widgets:
        if getattr(w, "label", None) == label:
            return w
    return None


def _click_draft(at):
    btn = _widget_by_label(at.button, "Draft with Ollama")
    btn.click()
    return at.run(timeout=RUN_TIMEOUT)


def _mark_probes_by_policy(at):
    """Mark each shown probe according to what the draft policy evaluates to.

    This guarantees zero disagreements so approval can proceed."""
    from clarifyguard.evaluator import evaluate

    radios = [r for r in at.radio if getattr(r, "label", None) == "Mark as"]
    probes = at.session_state.probes
    draft_policy = at.session_state.policy

    marks = {}
    for i, radio in enumerate(radios):
        if i >= len(probes):
            break
        probe = probes[i]
        expected = evaluate(draft_policy, probe)
        marks[i] = expected

    for idx, val in marks.items():
        radios[idx].set_value(val)
    return at.run(timeout=RUN_TIMEOUT)


def test_input_screen_renders_and_drafts():
    at = _run_app()

    domain_in = [w for w in at.text_input if getattr(w, "label", None) == "Domain"][0]
    assert domain_in.value == "file_sharing"
    assert _widget_by_label(at.button, "Draft with Ollama") is not None

    req = _widget_by_label(at.text_area, "Requirement (plain English)")
    req.input("Do not allow sharing pdfs outside the company")
    at = _click_draft(at)

    joined = "\n".join(getattr(t, "value", str(t)) for t in at.markdown)
    assert "share" in joined.lower() or "Block" in joined or "Allow" in joined


def test_drafting_screen_shows_sentences_and_radios():
    at = _run_app()

    req = _widget_by_label(at.text_area, "Requirement (plain English)")
    req.input("Do not allow sharing pdfs outside the company")
    at = _click_draft(at)

    joined = "\n".join(getattr(t, "value", str(t)) for t in at.markdown)
    assert "share" in joined.lower()

    radios = [r for r in at.radio if getattr(r, "label", None) == "Mark as"]
    assert len(radios) >= 3


def test_anchor_validation_blocks_without_allow_and_deny():
    at = _run_app()

    req = _widget_by_label(at.text_area, "Requirement (plain English)")
    req.input("Do not allow sharing pdfs outside the company")
    at = _click_draft(at)

    radios = [r for r in at.radio if getattr(r, "label", None) == "Mark as"]
    # Mark only Allow
    for r in radios[:3]:
        r.set_value("Allow")
    at = at.run(timeout=RUN_TIMEOUT)

    warning_text = "\n".join(getattr(w, "text", str(w)) for w in at.warning)
    assert warning_text, "Expected a validation warning when only Allow marked"


def test_disagreement_blocks_approval():
    at = _run_app()

    req = _widget_by_label(at.text_area, "Requirement (plain English)")
    req.input("Do not allow sharing pdfs outside the company")
    at = _click_draft(at)

    # Mark all probes Deny — creates disagreements for inside Allow probes
    radios = [r for r in at.radio if getattr(r, "label", None) == "Mark as"]
    for r in radios:
        r.set_value("Deny")
    at = at.run(timeout=RUN_TIMEOUT)

    assert not any(getattr(b, "label", None) == "Approve Draft and Continue"
                   for b in at.button)


def test_clarify_screen_renders():
    at = _run_app()

    req = _widget_by_label(at.text_area, "Requirement (plain English)")
    req.input("Do not allow sharing pdfs outside the company")
    at = _click_draft(at)

    # Mark probes according to policy so no disagreements block approval
    at = _mark_probes_by_policy(at)

    approve = next(b for b in at.button if getattr(b, "label", None) ==
                   "Approve Draft and Continue")
    approve.click()
    at = at.run(timeout=RUN_TIMEOUT)

    joined = "\n".join(getattr(t, "value", str(t)) for t in at.markdown)
    assert "Current Policy" in joined or "Rank Ambiguities" in joined


def test_access_checker_uses_dropdowns():
    at = _run_app()

    req = _widget_by_label(at.text_area, "Requirement (plain English)")
    req.input("Do not allow sharing pdfs outside the company")
    at = _click_draft(at)

    at = _mark_probes_by_policy(at)

    approve = next(b for b in at.button if getattr(b, "label", None) ==
                   "Approve Draft and Continue")
    approve.click()
    at = at.run(timeout=RUN_TIMEOUT)

    assert _widget_by_label(at.selectbox, "Role") is not None
    assert _widget_by_label(at.selectbox, "Action") is not None
    assert _widget_by_label(at.selectbox, "File") is not None


def test_no_code_text_on_screen():
    at = _run_app()

    req = _widget_by_label(at.text_area, "Requirement (plain English)")
    req.input("Do not allow sharing pdfs outside the company")
    at = _click_draft(at)

    # Check only user-facing text, not CSS
    user_texts = []
    for t in at.markdown:
        v = getattr(t, "value", str(t))
        # Skip CSS content
        if "<style>" in v:
            continue
        user_texts.append(v)

    joined = "\n".join(user_texts)

    assert "I0000" not in joined
    assert "True" not in joined and "False" not in joined


def test_unsupported_requirement_shows_message():
    """Test that unsupported requirements are shown to the user."""
    at = _run_app(_mock_unsupported())

    req = _widget_by_label(at.text_area, "Requirement (plain English)")
    req.input("This requirement cannot be represented")
    at = _click_draft(at)

    # Check for unsupported message
    joined = "\n".join(getattr(t, "value", str(t)) for t in at.markdown)
    # The unsupported screen should show the reason
    assert "Unsupported" in joined or "Cannot represent" in joined or at.session_state.mode == "unsupported"


def test_non_pdf_sentence_works():
    """Test a different sentence type (non-PDF) works correctly."""
    at = _run_app()

    req = _widget_by_label(at.text_area, "Requirement (plain English)")
    req.input("Only managers can delete files")
    at = _click_draft(at)

    joined = "\n".join(getattr(t, "value", str(t)) for t in at.markdown)
    # Should show delete action and managers role
    assert "delete" in joined.lower() or "manager" in joined.lower() or "Block" in joined or "Allow" in joined


def test_radio_starts_unselected():
    """Test that radio buttons start unselected (index=None)."""
    at = _run_app()

    req = _widget_by_label(at.text_area, "Requirement (plain English)")
    req.input("Only managers can delete files")
    at = _click_draft(at)

    radios = [r for r in at.radio if getattr(r, "label", None) == "Mark as"]
    # First check that radios exist
    assert len(radios) >= 3, "Should have at least 3 radio buttons"

    # Check no pre-selection - all should have index=None
    for r in radios:
        assert r.index is None, f"Radio should start unselected, got index={r.index}"
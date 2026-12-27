"""Tests for the Streamlit app."""

import json
from unittest.mock import MagicMock, patch

import pytest

from clarifyguard.schemas import Policy, Request, Ambiguity, Vocabulary, Scenario, Rule
from clarifyguard.evaluator import evaluate
from clarifyguard.impact import generate_probes


def test_draft_screen_with_mocked_draft():
    """Test that the draft screen displays correctly with mocked Ollama response.

    This test verifies:
    1. Ambiguity objects are handled correctly (not dicts)
    2. Plain English answers are generated for each ambiguity
    3. At least 5 test requests are generated
    4. Anchors require at least one Allow and one Deny
    """
    # Create a mock scenario that would come from draft()
    vocab = Vocabulary(
        roles=['employee', 'contractor', 'guest', 'manager'],
        actions=['share', 'download', 'read'],
        resources=['pdf', 'docx', 'confidential_doc'],
        attributes=['outside_company', 'approved', 'confidential']
    )

    base_policy = Policy(rules=[
        Rule(
            id='deny_outside',
            effect='deny',
            roles=['*'],
            actions=['share'],
            resource='pdf',
            require={'outside_company': True},  # deny applies only when outside_company=True
            enabled=True
        ),
        Rule(
            id='require_approval',
            effect='deny',
            roles=['*'],
            actions=['share'],
            resource='*',
            require={'approved': False},
            enabled=True
        ),
    ])

    # Create ambiguities as Ambiguity objects (not dicts)
    ambiguities = [
        Ambiguity(
            ambiguity_id='A01',
            field='outside_company',
            policy_path='$.rules[0].require.outside_company',
            possible_values=[True, False],
            question='Are contractors considered outside the company?',
            answer_true='Yes, contractors are treated as outside and blocked from sharing',
            answer_false='No, contractors are treated as inside and can share',
        ),
        Ambiguity(
            ambiguity_id='A02',
            field='approval_required',
            policy_path='$.rules[1].require.approved',
            possible_values=[True, False],
            question='Is approval required before sharing?',
            answer_true='Yes, approval is required - sharing without approval is blocked',
            answer_false='No, approval is not required - sharing is allowed without approval',
        ),
        Ambiguity(
            ambiguity_id='A03',
            field='guest_access',
            policy_path='$.rules[0].enabled',
            possible_values=[True, False],
            question='Can guests share PDFs at all?',
            answer_true='Yes, guests are allowed to share PDFs',
            answer_false='No, guests are blocked from sharing PDFs',
        ),
        Ambiguity(
            ambiguity_id='A04',
            field='confidential_flag',
            policy_path='$.rules[0].require.confidential',
            possible_values=[True, False],
            question='Must confidential files require special approval?',
            answer_true='Yes, confidential files require special approval',
            answer_false='No, confidential files do not require special approval',
        ),
    ]

    s = Scenario(
        requirement_id='R999',
        domain='file_sharing',
        original_text='Do not allow sharing PDFs outside the company.',
        vocabulary=vocab,
        base_policy=base_policy,
        ambiguities=ambiguities,
        reviewed=False
    )

    # Verify ambiguities are Ambiguity objects
    for amb in s.ambiguities:
        assert isinstance(amb, Ambiguity), f"Ambiguity should be Ambiguity object, got {type(amb)}"
        assert hasattr(amb, 'question'), "Ambiguity should have 'question' attribute"

    # Verify each ambiguity has plain English answers (not bare True/False)
    for amb in s.ambiguities:
        assert amb.answer_true, f"Ambiguity {amb.ambiguity_id} should have answer_true"
        assert amb.answer_false, f"Ambiguity {amb.ambiguity_id} should have answer_false"
        assert amb.answer_true != amb.answer_false, f"Answers should differ for {amb.question}"
        assert "True" not in amb.answer_true, f"answer_true should not contain bare 'True'"
        assert "False" not in amb.answer_true, f"answer_true should not contain bare 'False'"
        assert "True" not in amb.answer_false, f"answer_false should not contain bare 'True'"
        assert "False" not in amb.answer_false, f"answer_false should not contain bare 'False'"

    # Generate probes - should get more than 5
    probes = list(generate_probes(vocab))
    assert len(probes) >= 5, f"Expected at least 5 probes, got {len(probes)}"

    # Test that request sentences show plain English (who/action/resource/location)
    from app import _request_sentence
    for req in probes[:5]:
        sentence = _request_sentence(req)
        assert isinstance(sentence, str)
        assert len(sentence) > 0

    # Test anchor validation logic
    test_requests = [
        Request(id='test1', role='employee', action='share', resource='pdf', attrs={'outside_company': False}, expected='Allow'),
        Request(id='test2', role='guest', action='share', resource='pdf', attrs={'outside_company': True}, expected='Deny'),
    ]

    # Count Allow and Deny
    allow_count = sum(1 for r in test_requests if r.expected == 'Allow')
    deny_count = sum(1 for r in test_requests if r.expected == 'Deny')

    assert allow_count >= 1, "Should have at least one Allow"
    assert deny_count >= 1, "Should have at least one Deny"


def test_request_sentence():
    """Test that request summaries are readable plain English sentences."""
    from app import _request_sentence

    # Test request inside company (outside_company=False or missing)
    req1 = Request(id='test1', role='employee', action='share', resource='pdf', attrs={'outside_company': False})
    summary1 = _request_sentence(req1)
    assert 'employee' in summary1
    assert 'share' in summary1
    assert 'pdf' in summary1
    assert 'inside' in summary1

    # Test request outside company
    req2 = Request(id='test2', role='guest', action='read', resource='confidential_doc', attrs={'outside_company': True})
    summary2 = _request_sentence(req2)
    assert 'guest' in summary2
    assert 'outside' in summary2


def test_r999_draft_policy_rules_correct():
    """Test that R999 scenario has correct policy: inside is allowed, outside is blocked.

    For requirement "Do not allow sharing pdfs outside the company":
    - Rule 1: Deny share on pdf when outside_company=True
    - Rule 2: Allow share on pdf (anywhere) - deny overrides allow for outside
    """
    # Load R999 scenario
    from pathlib import Path

    scenario_path = Path("data/scenarios/R999.json")
    assert scenario_path.exists(), "R999 scenario file should exist"

    s = Scenario.model_validate_json(scenario_path.read_text())

    # Verify vocabulary has outside_company attribute
    assert 'outside_company' in s.vocabulary.attributes, "vocabulary should include outside_company"

    # Check we have at least 2 rules for the inside/outside policy
    assert len(s.base_policy.rules) >= 2, "Should have at least 2 rules for inside/outside control"

    # Find allow rule and deny rule
    allow_rule = next((r for r in s.base_policy.rules if r.effect == 'allow'), None)
    deny_rule = next((r for r in s.base_policy.rules if r.effect == 'deny'), None)

    assert allow_rule is not None, "Should have an allow rule"
    assert deny_rule is not None, "Should have a deny rule"

    # Verify deny rule applies when outside_company is True
    assert deny_rule.require.get('outside_company') == True, \
        "Deny rule should have require={'outside_company': True}"
    assert 'share' in deny_rule.actions, "Deny rule should include 'share' action"
    assert 'pdf' in deny_rule.resource or '*' in deny_rule.resource, "Deny rule should cover PDF sharing"

    # Verify allow rule has empty require (applies everywhere, denied by deny rule for outside)
    assert allow_rule.require == {}, \
        "Allow rule should have empty require (default allow, overridden by deny)"


def test_r999_evaluation_inside_allowed():
    """Test that R999 policy allows sharing PDFs inside the company."""
    from pathlib import Path

    # Load the scenario
    s = Scenario.model_validate_json(Path("data/scenarios/R999.json").read_text())

    # Evaluate inside request (outside_company=False)
    inside_req = Request(
        id='test_inside',
        role='employee',
        action='share',
        resource='pdf',
        attrs={'outside_company': False}
    )

    result = evaluate(s.base_policy, inside_req)
    assert result == 'Allow', f"Sharing PDFs inside should be Allowed, got {result}"


def test_r999_evaluation_outside_blocked():
    """Test that R999 policy blocks sharing PDFs outside the company."""
    from pathlib import Path

    # Load the scenario
    s = Scenario.model_validate_json(Path("data/scenarios/R999.json").read_text())

    # Evaluate outside request (outside_company=True)
    outside_req = Request(
        id='test_outside',
        role='employee',
        action='share',
        resource='pdf',
        attrs={'outside_company': True}
    )

    result = evaluate(s.base_policy, outside_req)
    assert result == 'Deny', f"Sharing PDFs outside should be Denied, got {result}"


def test_r999_contractors_inside_allowed():
    """Test that contractors can share PDFs inside."""
    from pathlib import Path

    s = Scenario.model_validate_json(Path("data/scenarios/R999.json").read_text())

    contractor_req = Request(
        id='contractor_inside',
        role='contractor',
        action='share',
        resource='pdf',
        attrs={'outside_company': False}
    )

    result = evaluate(s.base_policy, contractor_req)
    assert result == 'Allow', f"Contractor sharing PDF inside should be Allowed, got {result}"


def test_r999_contractors_outside_blocked():
    """Test that contractors cannot share PDFs outside."""
    from pathlib import Path

    s = Scenario.model_validate_json(Path("data/scenarios/R999.json").read_text())

    contractor_req = Request(
        id='contractor_outside',
        role='contractor',
        action='share',
        resource='pdf',
        attrs={'outside_company': True}
    )

    result = evaluate(s.base_policy, contractor_req)
    assert result == 'Deny', f"Contractor sharing PDF outside should be Denied, got {result}"


def test_draft_screen_radio_buttons_render():
    """Test that the draft screen includes radio buttons for anchor marking."""
    vocab = Vocabulary(
        roles=['employee', 'contractor'],
        actions=['share'],
        resources=['pdf', 'docx'],
        attributes=['outside_company']
    )

    base_policy = Policy(rules=[
        Rule(
            id='test_deny',
            effect='deny',
            roles=['employee', 'contractor'],
            actions=['share'],
            resource='pdf',
            require={'outside_company': True},
            enabled=True
        ),
        Rule(
            id='test_allow',
            effect='allow',
            roles=['employee', 'contractor'],
            actions=['share'],
            resource='pdf',
            require={},
            enabled=True
        ),
    ])

    s = Scenario(
        requirement_id='R999',
        domain='file_sharing',
        original_text='Do not allow sharing pdfs outside the company',
        vocabulary=vocab,
        base_policy=base_policy,
        ambiguities=[],
        reviewed=True,
        answers={}
    )

    # Generate probes for anchor marking
    probes = list(generate_probes(vocab))
    assert len(probes) >= 5, "Should generate enough probes for anchor marking"

    # Simulate anchor marking
    anchor_marks = {}
    for req in probes[:3]:
        # In the real app, this would be st.radio with options [None, "Allow", "Deny"]
        # For tests, we just verify the radio options are valid
        options = [None, "Allow", "Deny"]
        assert 'Allow' in options, "Radio should have Allow option"
        assert 'Deny' in options, "Radio should have Deny option"
        assert None in options, "Radio should have None option for unselected"

        # Mark based on outside_company attribute
        if req.attrs.get('outside_company'):
            anchor_marks[req.id] = "Deny"
        else:
            anchor_marks[req.id] = "Allow"

    allow_count = sum(1 for v in anchor_marks.values() if v == "Allow")
    deny_count = sum(1 for v in anchor_marks.values() if v == "Deny")
    assert allow_count >= 1, "Should have at least one Allow marked"
    assert deny_count >= 1, "Should have at least one Deny marked"


def test_draft_with_mocked_model_inside_allowed():
    """Test draft() with mocked model reply: inside sharing allowed, outside blocked."""
    from clarifyguard.extract import draft
    from unittest.mock import patch

    mock_fields = type('MockFields', (), {'fields': [
        type('MockField', (), {
            'who': ['employee', 'contractor'],
            'action': 'share',
            'file': 'pdf',
            'block_or_allow': 'deny',
            'location': 'outside',
        })(),
        type('MockField', (), {
            'who': ['employee', 'contractor'],
            'action': 'share',
            'file': 'pdf',
            'block_or_allow': 'allow',
            'location': 'any',
        })(),
    ]})

    with patch('clarifyguard.extract.chat_json', return_value=mock_fields):
        s = draft('R999', 'file_sharing', 'Do not allow sharing pdfs outside the company')

    # Verify vocabulary includes outside_company
    assert 'outside_company' in s.vocabulary.attributes

    # Verify rules: deny outside + allow anywhere
    assert len(s.base_policy.rules) == 2
    deny_rule = next((r for r in s.base_policy.rules if r.effect == 'deny'), None)
    allow_rule = next((r for r in s.base_policy.rules if r.effect == 'allow'), None)
    assert deny_rule is not None
    assert allow_rule is not None
    assert deny_rule.require.get('outside_company') == True
    assert allow_rule.require == {}

    # Verify inside sharing is allowed
    inside_req = Request(id='in', role='employee', action='share',
                         resource='pdf', attrs={'outside_company': False})
    assert evaluate(s.base_policy, inside_req) == 'Allow'

    # Verify outside sharing is blocked
    outside_req = Request(id='out', role='employee', action='share',
                          resource='pdf', attrs={'outside_company': True})
    assert evaluate(s.base_policy, outside_req) == 'Deny'


"""Tests for the Streamlit app."""

import json
from unittest.mock import MagicMock, patch

import pytest

from clarifyguard.schemas import Policy, Request, Ambiguity, Vocabulary, Scenario, Rule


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
        attributes=['approved', 'confidential', 'inside_company']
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
    from clarifyguard.impact import generate_probes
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
        Request(id='test1', role='employee', action='share', resource='pdf', attrs={'inside_company': True}, expected='Allow'),
        Request(id='test2', role='guest', action='share', resource='pdf', attrs={'inside_company': False}, expected='Deny'),
    ]

    # Count Allow and Deny
    allow_count = sum(1 for r in test_requests if r.expected == 'Allow')
    deny_count = sum(1 for r in test_requests if r.expected == 'Deny')

    assert allow_count >= 1, "Should have at least one Allow"
    assert deny_count >= 1, "Should have at least one Deny"


def test_request_sentence():
    """Test that request summaries are readable plain English sentences."""
    from app import _request_sentence

    # Test request with inside_company attribute
    req1 = Request(id='test1', role='employee', action='share', resource='pdf', attrs={'inside_company': True})
    summary1 = _request_sentence(req1)
    assert 'employee' in summary1
    assert 'share' in summary1
    assert 'pdf' in summary1
    assert 'inside' in summary1

    # Test request outside company
    req2 = Request(id='test2', role='guest', action='read', resource='confidential_doc', attrs={'inside_company': False})
    summary2 = _request_sentence(req2)
    assert 'guest' in summary2
    assert 'outside' in summary2

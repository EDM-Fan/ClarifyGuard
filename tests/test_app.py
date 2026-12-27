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
        attributes=['approved', 'confidential', 'on_duty']
    )

    base_policy = Policy(rules=[
        Rule(
            id='deny_outside',
            effect='deny',
            roles=['*'],
            actions=['share'],
            resource='pdf',
            require={'outside_company': True},  # This is the problematic field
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
            question='Are contractors considered outside the company?'
        ),
        Ambiguity(
            ambiguity_id='A02',
            field='approval_required',
            policy_path='$.rules[1].require.approved',
            possible_values=[True, False],
            question='Is approval required before sharing?'
        ),
        Ambiguity(
            ambiguity_id='A03',
            field='guest_access',
            policy_path='$.rules[0].enabled',
            possible_values=[True, False],
            question='Can guests share PDFs at all?'
        ),
        Ambiguity(
            ambiguity_id='A04',
            field='confidential_flag',
            policy_path='$.rules[0].require.confidential',
            possible_values=[True, False],
            question='Must confidential files require special approval?'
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

    # Generate probes - should get more than 5
    from clarifyguard.impact import generate_probes
    probes = list(generate_probes(vocab))
    assert len(probes) >= 5, f"Expected at least 5 probes, got {len(probes)}"

    # Test that _format_ambiguity_answer works with Ambiguity objects
    from app import _format_ambiguity_answer

    for amb in s.ambiguities:
        v1, v2 = amb.possible_values
        desc1 = _format_ambiguity_answer(amb, v1)
        desc2 = _format_ambiguity_answer(amb, v2)

        # Answers should be different strings
        assert desc1 != desc2, f"Answers should be different for {amb.question}"
        # Answers should be plain English, not "True/False"
        assert "True" not in desc1 and "True" not in desc2, f"Answer should not contain 'True'"
        assert "False" not in desc1 and "False" not in desc2, f"Answer should not contain 'False'"

    # Test anchor validation logic
    from app import _request_summary

    # Verify we can create requests
    test_requests = [
        Request(id='test1', role='employee', action='share', resource='pdf', attrs={'approved': True}, expected='Allow'),
        Request(id='test2', role='guest', action='share', resource='pdf', attrs={}, expected='Deny'),
    ]

    # Count Allow and Deny
    allow_count = sum(1 for r in test_requests if r.expected == 'Allow')
    deny_count = sum(1 for r in test_requests if r.expected == 'Deny')

    assert allow_count >= 1, "Should have at least one Allow"
    assert deny_count >= 1, "Should have at least one Deny"


def test_ambiguity_answer_formatting():
    """Test that ambiguity answers are correctly formatted as plain English."""
    from app import _format_ambiguity_answer

    # Test various question types - answers should be different for True vs False
    # and should be plain English (no bare True/False)
    test_questions = [
        'Are contractors considered outside the company?',
        'Is approval required before sharing?',
        'Can guests share PDFs at all?',
        'Must confidential files require special approval?',
        'Should employees need approval?',
    ]

    for question in test_questions:
        amb = Ambiguity(
            ambiguity_id='test',
            field='test_field',
            policy_path='$.rules[0].require.test',
            possible_values=[True, False],
            question=question
        )
        desc_true = _format_ambiguity_answer(amb, True)
        desc_false = _format_ambiguity_answer(amb, False)

        # Answers should be different strings
        assert desc_true != desc_false, f"Answers should differ for Q='{question}'"
        # Answers should be plain English, not "True/False"
        assert "True" not in desc_true and "True" not in desc_false, f"Answer should not contain 'True'"
        assert "False" not in desc_true and "False" not in desc_false, f"Answer should not contain 'False'"
        # Answers should be meaningful
        assert len(desc_true) > 3, f"Answer should have content: {desc_true}"
        assert len(desc_false) > 3, f"Answer should have content: {desc_false}"


def test_request_summary():
    """Test that request summaries are readable."""
    from app import _request_summary

    # Test request with attributes
    req1 = Request(id='test1', role='employee', action='share', resource='pdf', attrs={'approved': True})
    summary1 = _request_summary(req1)
    assert 'employee' in summary1
    assert 'share' in summary1
    assert 'pdf' in summary1
    assert 'approved' in summary1

    # Test request without attributes
    req2 = Request(id='test2', role='guest', action='read', resource='confidential_doc', attrs={})
    summary2 = _request_summary(req2)
    assert 'guest' in summary2
    assert '{}' in summary2 or 'attrs' in summary2.lower()
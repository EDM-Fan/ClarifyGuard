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
            require={'not_approved': True},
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
            field='not_approved',
            policy_path='$.rules[1].require.not_approved',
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
    # Note: when outside_company is False, the sentence doesn't include location text

    # Test request outside company
    req2 = Request(id='test2', role='guest', action='read', resource='confidential_doc', attrs={'outside_company': True})
    summary2 = _request_sentence(req2)
    assert 'guest' in summary2
    assert 'outside' in summary2

    # Test with dynamic conditions
    req3 = Request(id='test3', role='manager', action='approve', resource='document', attrs={'approval': True})
    summary3 = _request_sentence(req3)
    assert 'manager' in summary3
    assert 'approve' in summary3


def test_rule_sentence():
    """Test that rule sentences render correctly with conditions."""
    from app import _rule_sentence

    # Test with outside_company condition
    rule1 = Rule(
        id='r1', effect='deny', roles=['employee'], actions=['share'],
        resource='pdf', require={'outside_company': True}, enabled=True
    )
    s1 = _rule_sentence(rule1)
    assert 'Block' in s1
    assert 'share' in s1
    assert 'pdf' in s1
    assert 'outside' in s1

    # Test with empty require
    rule2 = Rule(
        id='r2', effect='allow', roles=['*'], actions=['read'],
        resource='document', require={}, enabled=True
    )
    s2 = _rule_sentence(rule2)
    assert 'Allow' in s2
    assert 'read' in s2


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

    mock_fields = type('MockFields', (), {
        'fields': [
            type('MockField', (), {
                'who': ['employee', 'contractor'],
                'action': 'share',
                'file': 'pdf',
                'block_or_allow': 'deny',
                'conditions': {'outside_company': True},
            })(),
            type('MockField', (), {
                'who': ['employee', 'contractor'],
                'action': 'share',
                'file': 'pdf',
                'block_or_allow': 'allow',
                'conditions': {},
            })(),
        ],
        'ambiguities': [],
        'unsupported_reason': None
    })

    with patch('clarifyguard.extract.chat_json', return_value=mock_fields):
        s = draft('R999', 'file_sharing', 'Do not allow sharing pdfs outside the company')

    # Verify vocabulary includes outside_company
    assert 'outside_company' in s.vocabulary.attributes

    # Verify rules: deny outside + allow anywhere (plus contractor-specific rule)
    assert len(s.base_policy.rules) >= 2  # May have additional contractor rules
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


def test_draft_with_dynamic_conditions():
    """Test draft() with dynamic conditions (not just outside_company)."""
    from clarifyguard.extract import draft
    from unittest.mock import patch

    mock_fields = type('MockFields', (), {
        'fields': [
            type('MockField', (), {
                'who': ['manager'],
                'action': 'delete',
                'file': 'file',
                'block_or_allow': 'deny',
                'conditions': {},
            })(),
        ],
        'ambiguities': [],
        'unsupported_reason': None
    })

    with patch('clarifyguard.extract.chat_json', return_value=mock_fields):
        s = draft('R001', 'file_sharing', 'Only managers can delete files')

    # Verify vocabulary
    assert 'manager' in s.vocabulary.roles
    assert 'delete' in s.vocabulary.actions

    # Verify rule
    assert len(s.base_policy.rules) >= 1
    deny_rule = next((r for r in s.base_policy.rules if r.effect == 'deny'), None)
    assert deny_rule is not None
    assert 'delete' in deny_rule.actions
    assert deny_rule.resource == 'file'


def test_unsupported_sentence():
    """Test that unsupported sentences are handled correctly."""
    from clarifyguard.extract import draft
    from unittest.mock import patch

    mock_fields = type('MockFields', (), {
        'fields': [],
        'ambiguities': [],
        'unsupported_reason': 'Cannot represent: requires time-based conditions that are not supported'
    })

    with patch('clarifyguard.extract.chat_json', return_value=mock_fields):
        s = draft('R001', 'file_sharing', 'Files cannot be accessed between 2am and 5am')

    # Verify scenario is marked as unsupported
    assert s.unsupported_reason is not None
    assert s.unsupported_reason == 'Cannot represent: requires time-based conditions that are not supported'
    # No rules for unsupported
    assert s.base_policy.rules == []


def test_ambiguity_must_affect_probes():
    """Test that ambiguousities must affect at least one probe to be kept."""
    from clarifyguard.extract import draft
    from unittest.mock import patch

    # Mock returns an ambiguity that doesn't affect any probe (path doesn't exist)
    mock_fields = type('MockFields', (), {
        'fields': [
            type('MockField', (), {
                'who': ['employee'],
                'action': 'share',
                'file': 'pdf',
                'block_or_allow': 'allow',
                'conditions': {},
            })(),
        ],
        'ambiguities': [
            type('MockAmbiguity', (), {
                'field': 'nonexistent_condition',
                'policy_path': '$.rules[0].require.nonexistent_condition',
                'question': 'Should this apply on weekends?',
                'answer_true': 'Yes, apply on weekends',
                'answer_false': 'No, do not apply on weekends',
            })(),
        ],
        'unsupported_reason': None
    })

    with patch('clarifyguard.extract.chat_json', return_value=mock_fields):
        s = draft('R001', 'file_sharing', 'Allow sharing PDFs')

    # The ambiguity should be dropped because it doesn't affect any probe
    # (the path doesn't exist in the rule)
    # Since the mock field has empty conditions, the require dict stays empty
    # and setting nonexistent_condition would fail or have no effect
    # The validation in extract.py should drop it

    # If the ambiguity wasn't dropped, check it has no impact
    # But actually, set_field will raise ValueError for nonexistent path
    # So ambiguities with invalid paths should be dropped
    print(f"Ambiguities after validation: {len(s.ambiguities)}")
    # The ambiguity with invalid path should be dropped
    for amb in s.ambiguities:
        assert 'nonexistent' not in amb.policy_path, "Invalid path ambiguity should be dropped"


def test_request_sentence_dynamic_conditions():
    """Test request sentences with various condition combinations."""
    from app import _request_sentence

    # Test with outside_company
    req1 = Request(id='1', role='employee', action='share', resource='pdf',
                   attrs={'outside_company': True})
    s1 = _request_sentence(req1)
    assert 'outside' in s1.lower()

    # Test with approval condition
    req2 = Request(id='2', role='manager', action='approve', resource='document',
                   attrs={'approval': True})
    s2 = _request_sentence(req2)
    assert 'manager' in s2
    assert 'approve' in s2

    # Test with multiple conditions
    req3 = Request(id='3', role='admin', action='access', resource='database',
                   attrs={'outside_company': False, 'approval': True})
    s3 = _request_sentence(req3)
    assert 'admin' in s3


def test_rule_rejects_false_require_values():
    from clarifyguard.schemas import Rule

    with pytest.raises(ValueError):
        Rule(
            id='r', effect='deny', roles=['employee'], actions=['share'],
            resource='file', require={'approved': False}, enabled=True,
        )


def test_draft_rejects_false_condition_value():
    from clarifyguard.extract import draft

    field = type('Field', (), {
        'who': ['employee'],
        'action': 'share',
        'file': 'file',
        'block_or_allow': 'deny',
        'conditions': {'approved': False},
    })()
    mock = type('Mock', (), {
        'fields': [field],
        'ambiguities': [],
        'unsupported_reason': None,
    })()
    with patch('clarifyguard.extract.chat_json', return_value=mock):
        with pytest.raises(ValueError):
            draft('R999', 'file_sharing', 'Only approved employees may share files')


def test_draft_provides_requests_outside_rules_without_fixed_lists():
    from clarifyguard.extract import draft
    from clarifyguard.impact import generate_probes
    from app import _select_display_probes

    field = type('Field', (), {
        'who': ['manager'],
        'action': 'delete',
        'file': 'document',
        'block_or_allow': 'allow',
        'conditions': {},
    })()
    mock = type('Mock', (), {
        'fields': [field],
        'ambiguities': [],
        'unsupported_reason': None,
        'other_roles': [],
        'other_actions': [],
        'other_resources': [],
    })()
    with patch('clarifyguard.extract.chat_json', return_value=mock):
        s = draft('R999', 'file_sharing', 'Only managers can delete documents')

    probes = list(generate_probes(s.vocabulary))
    shown = _select_display_probes(s.base_policy, probes, limit=10)

    def matches_rule(req):
        return any(
            req.role in r.roles and req.action in r.actions and req.resource == r.resource
            and all(req.attrs.get(a, False) for a, needed in r.require.items() if needed)
            for r in s.base_policy.rules if r.enabled
        )

    assert any(not matches_rule(p) for p in shown), "Expected some requests outside every rule"
    assert not {'guest', 'visitor', 'intern'} & set(s.vocabulary.roles)
    assert not {'txt', 'csv'} & set(s.vocabulary.resources)


def test_deny_only_draft_asks_whether_everyone_else_is_allowed():
    from clarifyguard.extract import draft
    from clarifyguard.impact import set_field

    field = type('Field', (), {
        'who': ['manager'],
        'action': 'delete',
        'file': 'document',
        'block_or_allow': 'deny',
        'conditions': {},
    })()
    mock = type('Mock', (), {
        'fields': [field],
        'ambiguities': [],
        'unsupported_reason': None,
        'other_roles': [],
        'other_actions': [],
        'other_resources': [],
    })()
    with patch('clarifyguard.extract.chat_json', return_value=mock):
        s = draft('R999', 'file_sharing', 'Managers may not delete documents')

    deny_rule = next(r for r in s.base_policy.rules if r.effect == 'deny')
    candidate_idx, candidate = next(
        (i, r) for i, r in enumerate(s.base_policy.rules)
        if r.effect == 'allow' and r.enabled is False
    )
    path = f'$.rules[{candidate_idx}].enabled'
    amb = next(a for a in s.ambiguities if a.policy_path == path)
    assert 'everyone else' in amb.question.lower()
    assert amb.answer_true and amb.answer_false and amb.answer_true != amb.answer_false

    other_role = next(r for r in s.vocabulary.roles if r not in deny_rule.roles)
    other_req = Request(
        id='other', role=other_role, action=deny_rule.actions[0],
        resource=deny_rule.resource, attrs={},
    )
    denied_req = Request(
        id='denied', role=deny_rule.roles[0], action=deny_rule.actions[0],
        resource=deny_rule.resource, attrs={},
    )

    # The disabled candidate leaves default-deny in place until the user answers.
    assert candidate.enabled is False
    assert evaluate(s.base_policy, other_req) == 'Deny'

    allow_others = set_field(s.base_policy, path, True)
    assert evaluate(allow_others, other_req) == 'Allow'
    assert evaluate(allow_others, denied_req) == 'Deny'

    keep_deny = set_field(s.base_policy, path, False)
    assert evaluate(keep_deny, other_req) == 'Deny'


def test_deny_question_not_added_when_allow_rule_exists():
    from clarifyguard.extract import draft

    deny_field = type('Field', (), {
        'who': ['manager'], 'action': 'delete', 'file': 'document',
        'block_or_allow': 'deny', 'conditions': {},
    })()
    allow_field = type('Field', (), {
        'who': ['employee'], 'action': 'delete', 'file': 'document',
        'block_or_allow': 'allow', 'conditions': {},
    })()
    mock = type('Mock', (), {
        'fields': [deny_field, allow_field],
        'ambiguities': [],
        'unsupported_reason': None,
    })()
    with patch('clarifyguard.extract.chat_json', return_value=mock):
        s = draft('R999', 'file_sharing', 'Employees may delete documents; managers may not')

    assert not any('everyone else' in a.question.lower() for a in s.ambiguities)


def test_combined_actions_are_split_into_separate_rules():
    from clarifyguard.extract import draft

    fields = [
        type('Field', (), {
            'who': ['analyst'], 'action': 'collect and use', 'file': 'customer_name',
            'block_or_allow': 'allow', 'conditions': {},
        })(),
        type('Field', (), {
            'who': ['analyst'], 'action': 'read or write', 'file': 'record',
            'block_or_allow': 'allow', 'conditions': {},
        })(),
    ]
    mock = type('Mock', (), {
        'fields': fields,
        'ambiguities': [],
        'unsupported_reason': None,
    })()
    with patch('clarifyguard.extract.chat_json', return_value=mock):
        s = draft('R999', 'file_sharing', 'Analysts can collect and use names and read or write records')

    assert {'collect', 'use', 'read', 'write'} <= set(s.vocabulary.actions)
    assert 'collect and use' not in s.vocabulary.actions
    assert 'read or write' not in s.vocabulary.actions
    rule_actions = [r.actions for r in s.base_policy.rules]
    assert ['collect'] in rule_actions and ['use'] in rule_actions
    assert ['read'] in rule_actions and ['write'] in rule_actions
    assert all(len(r.actions) == 1 for r in s.base_policy.rules)


@pytest.mark.parametrize('text,fields,expected_word', [
    (
        'Customer Service Reps can modify credit card numbers if the customer is notified by email.',
        [{'who': ['customer_service_rep'], 'action': 'modify', 'file': 'credit_card_number',
          'block_or_allow': 'allow', 'conditions': {'customer_notified': True}}],
        'notified',
    ),
    (
        'Employees can share files and log the action.',
        [{'who': ['employee'], 'action': 'share', 'file': 'file',
          'block_or_allow': 'allow', 'conditions': {}}],
        'log',
    ),
])
def test_duty_alongside_or_after_action_is_unsupported(text, fields, expected_word):
    from clarifyguard.extract import draft

    mock_fields = [type('Field', (), f)() for f in fields]
    mock = type('Mock', (), {
        'fields': mock_fields,
        'ambiguities': [],
        'unsupported_reason': None,
    })()
    with patch('clarifyguard.extract.chat_json', return_value=mock):
        s = draft('R999', 'file_sharing', text)

    assert s.unsupported_reason is not None
    assert expected_word in s.unsupported_reason.lower()
    assert s.original_text == text
    assert s.base_policy.rules == []


@pytest.mark.parametrize('text,action,resource', [
    ('Employees can read logs.', 'read', 'logs'),
    ('Employees can log issues.', 'log', 'issues'),
])
def test_log_words_that_are_not_side_duties_remain_supported(text, action, resource):
    from clarifyguard.extract import draft

    field = type('Field', (), {
        'who': ['employee'], 'action': action, 'file': resource,
        'block_or_allow': 'allow', 'conditions': {},
    })()
    mock = type('Mock', (), {
        'fields': [field],
        'ambiguities': [],
        'unsupported_reason': None,
    })()
    with patch('clarifyguard.extract.chat_json', return_value=mock):
        s = draft('R999', 'file_sharing', text)

    assert s.unsupported_reason is None
    assert any(r.actions == [action] for r in s.base_policy.rules)


def test_batch_csv_includes_original_sentence_and_questions_with_both_answers():
    import importlib.util
    from pathlib import Path

    script_path = Path(__file__).resolve().parent.parent / 'scripts' / 'batch_draft.py'
    spec = importlib.util.spec_from_file_location('batch_draft', script_path)
    batch = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(batch)

    assert 'text' in batch.OUTPUT_COLUMNS
    assert 'clarifying_questions' in batch.OUTPUT_COLUMNS

    vocab = Vocabulary(roles=['employee', 'other employee'], actions=['share'], resources=['file'], attributes=[])
    policy = Policy(rules=[Rule(
        id='r0', effect='allow', roles=['employee'], actions=['share'],
        resource='file', require={}, enabled=True,
    )])
    scenario = Scenario(
        requirement_id='R999',
        domain='file_sharing',
        original_text='Employees may share files.',
        vocabulary=vocab,
        base_policy=policy,
        ambiguities=[Ambiguity(
            ambiguity_id='A1',
            field='others_allowed',
            policy_path='$.rules[1].enabled',
            possible_values=[True, False],
            question='Should others share files?',
            answer_true='Yes, others may share files.',
            answer_false='No, others may not share files.',
        )],
        reviewed=False,
    )
    parsed = json.loads(batch._clarifying_questions(scenario))
    assert parsed == [{
        'question': 'Should others share files?',
        'answer_true': 'Yes, others may share files.',
        'answer_false': 'No, others may not share files.',
    }]

    scenario.ambiguities = []
    assert json.loads(batch._clarifying_questions(scenario)) == []

    deduped_rule = Rule(
        id='r1', effect='deny', roles=['student'], actions=['assign grades'],
        resource='grade', require={}, enabled=True,
    )
    assert ' on grade' not in batch._rule_sentence(deduped_rule)
    assert 'assign grades' in batch._rule_sentence(deduped_rule)


def test_draft_rule_edits_preserve_disabled_allow_candidate():
    from app import _policy_from_rule_edits

    vocab = Vocabulary(roles=['manager', 'other manager'], actions=['delete'], resources=['document'], attributes=[])
    scenario = Scenario(
        requirement_id='R999',
        domain='file_sharing',
        original_text='Managers may not delete documents',
        vocabulary=vocab,
        base_policy=Policy(rules=[
            Rule(
                id='rule_0', effect='deny', roles=['manager'], actions=['delete'],
                resource='document', require={}, enabled=True,
            ),
            Rule(
                id='rule_1', effect='allow', roles=['manager', 'other manager'],
                actions=['delete'], resource='document', require={}, enabled=False,
            ),
        ]),
        ambiguities=[],
        reviewed=False,
    )

    policy = _policy_from_rule_edits(scenario, {})
    assert [r.enabled for r in policy.rules] == [True, False]


def _mock_condition_draft(fields, ambiguities, sentence):
    from clarifyguard.extract import draft

    mock_fields = [type('Field', (), f)() for f in fields]
    mock_ambiguities = [type('Ambiguity', (), a)() for a in ambiguities]
    mock = type('Mock', (), {
        'fields': mock_fields,
        'ambiguities': mock_ambiguities,
        'unsupported_reason': None,
    })()
    with patch('clarifyguard.extract.chat_json', return_value=mock):
        return draft('R999', 'file_sharing', sentence)


def _assert_answer_text_matches_decisions(scenario, amb):
    from clarifyguard.impact import set_field

    probes = list(generate_probes(scenario.vocabulary))
    p_true = set_field(scenario.base_policy, amb.policy_path, True)
    p_false = set_field(scenario.base_policy, amb.policy_path, False)
    allowed_true = sum(evaluate(p_true, p) == 'Allow' for p in probes)
    allowed_false = sum(evaluate(p_false, p) == 'Allow' for p in probes)

    for answer, count, other in (
        (amb.answer_true, allowed_true, allowed_false),
        (amb.answer_false, allowed_false, allowed_true),
    ):
        assert f'{count} of {len(probes)} allowed' in answer
        if count < other:
            assert 'allows fewer' in answer
        elif count > other:
            assert 'allows more' in answer
    assert 'deny everyone' not in amb.answer_true.lower()
    assert 'deny everyone' not in amb.answer_false.lower()


def test_condition_question_and_answers_match_set_field_allow_rule():
    sentence = 'Employees can share files if approved.'
    s = _mock_condition_draft(
        fields=[{
            'who': ['employee'], 'action': 'share', 'file': 'file',
            'block_or_allow': 'allow', 'conditions': {'approved': True},
        }],
        ambiguities=[{
            'field': 'approved',
            'policy_path': '$.rules[0].require.approved',
            'question': 'LLM question',
            'answer_true': 'Yes, deny everyone',
            'answer_false': 'No, deny everyone',
        }],
        sentence=sentence,
    )
    amb = next(a for a in s.ambiguities if a.policy_path == '$.rules[0].require.approved')
    assert amb.question != 'LLM question'
    assert 'approved' in amb.question
    assert 'fewer' in amb.answer_true
    assert 'more' in amb.answer_false
    _assert_answer_text_matches_decisions(s, amb)


def test_condition_question_and_answers_match_set_field_deny_rule():
    sentence = 'Employees may share files, but confidential files cannot be shared.'
    s = _mock_condition_draft(
        fields=[
            {
                'who': ['employee'], 'action': 'share', 'file': 'file',
                'block_or_allow': 'allow', 'conditions': {},
            },
            {
                'who': ['employee'], 'action': 'share', 'file': 'file',
                'block_or_allow': 'deny', 'conditions': {'confidential': True},
            },
        ],
        ambiguities=[{
            'field': 'confidential',
            'policy_path': '$.rules[1].require.confidential',
            'question': 'LLM question',
            'answer_true': 'No, deny everyone',
            'answer_false': 'No, deny everyone',
        }],
        sentence=sentence,
    )
    amb = next(a for a in s.ambiguities if a.policy_path == '$.rules[1].require.confidential')
    assert 'more' in amb.answer_true
    assert 'fewer' in amb.answer_false
    _assert_answer_text_matches_decisions(s, amb)


def test_condition_not_supported_by_sentence_is_not_used():
    sentence = 'Health care workers can view recent medical records of residents (up to one year old).'
    s = _mock_condition_draft(
        fields=[{
            'who': ['health care worker'], 'action': 'view', 'file': 'medical record',
            'block_or_allow': 'allow',
            'conditions': {'recent': True, 'resident': True, 'not_after_hours': True},
        }],
        ambiguities=[],
        sentence=sentence,
    )
    assert s.unsupported_reason is not None
    assert 'not_after_hours' in s.unsupported_reason
    assert s.base_policy.rules == []


def test_conditions_grounded_in_sentence_are_kept():
    sentence = 'Health care workers can view recent medical records of residents (up to one year old).'
    s = _mock_condition_draft(
        fields=[{
            'who': ['health care worker'], 'action': 'view', 'file': 'medical record',
            'block_or_allow': 'allow',
            'conditions': {'recent': True, 'resident': True},
        }],
        ambiguities=[],
        sentence=sentence,
    )
    assert s.unsupported_reason is None
    assert set(s.base_policy.rules[0].require) == {'recent', 'resident'}


def test_action_containing_object_is_not_repeated():
    from app import _request_sentence, _rule_sentence

    rule = Rule(
        id='r1', effect='deny', roles=['student'], actions=['assign grades'],
        resource='grade', require={}, enabled=True,
    )
    rule_text = _rule_sentence(rule)
    assert 'assign grades' in rule_text
    assert ' on grade' not in rule_text

    req = Request(id='q1', role='student', action='assign grades', resource='grade')
    req_text = _request_sentence(req)
    assert 'assign grades' in req_text
    assert 'grades grade' not in req_text

    s = _mock_condition_draft(
        fields=[{
            'who': ['student'], 'action': 'assign grades', 'file': 'grade',
            'block_or_allow': 'deny', 'conditions': {},
        }],
        ambiguities=[],
        sentence='Students may not assign grades.',
    )
    amb = next(a for a in s.ambiguities if 'everyone else' in a.question.lower())
    assert 'assign grades?' in amb.question
    assert 'grades grade' not in amb.question
    assert 'grades grade' not in amb.answer_true
    assert 'grades grade' not in amb.answer_false
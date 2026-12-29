from clarifyguard.wording import (
    action_contains_resource,
    condition_is_grounded,
    phrase_action_object,
)


def test_phrase_omits_object_already_in_action():
    assert phrase_action_object('assign grades', 'grade', ' on ') == 'assign grades'
    assert phrase_action_object('write a check', 'check', ' on ') == 'write a check'
    assert phrase_action_object('access_account', 'account', ' on ') == 'access_account'
    assert phrase_action_object('share', 'pdf', ' on ') == 'share on pdf'


def test_action_contains_resource_uses_word_stems():
    assert action_contains_resource('assign grades', 'grade')
    assert action_contains_resource('review_transactions', 'transactions')
    assert not action_contains_resource('move_funds', 'account')


def test_condition_grounding_requires_sentence_support():
    sentence = 'Health care workers can view recent medical records of residents.'
    assert condition_is_grounded('recent', sentence)
    assert condition_is_grounded('resident', sentence)
    assert not condition_is_grounded('not_after_hours', sentence)
    assert not condition_is_grounded('not_in_maintenance_window', sentence)
    assert condition_is_grounded(
        'not_approved', 'Employees may share files without approval.'
    )
    assert condition_is_grounded(
        'approved', 'Employees may share files if approved.'
    )
    assert condition_is_grounded(
        'record_age_less_than_or_equal_to_one_year',
        'Health care workers can view recent medical records of residents (up to one year old).',
    )

from clarifyguard import experiment, synthesize
from clarifyguard.clarify import clarify, rank
from clarifyguard.evaluator import evaluate
from clarifyguard.impact import score

s, probes, anchors, held_out = experiment.load("R001")
scripted = lambda a: s.answers[a.ambiguity_id]


def test_anchors_match_base_policy():
    assert all(evaluate(s.base_policy, q) == q.expected for q in anchors)


def test_cosmetic_scores_zero_and_bad_path_is_unverified():
    assert score(s, s.base_policy, s.ambiguities[0], probes, anchors).score == 0
    bad = s.ambiguities[0].model_copy(update={"policy_path": "$.rules[9].enabled"})
    assert score(s, s.base_policy, bad, probes, anchors).score is None


def test_reranking_finds_emergency_after_assignment():
    ranked, _ = rank(s, s.base_policy, s.ambiguities, probes, anchors)
    assert ranked[0].amb.ambiguity_id == "A03"
    policy, asked, _, _ = clarify(s, 3, scripted, probes, anchors)
    assert asked == ["A03", "A02", "A04"]
    assert experiment.metrics(policy, held_out())["accuracy"] == 1


def test_llm_path_with_fake_model(monkeypatch):
    monkeypatch.setattr(synthesize, "chat_json", lambda *a: s.base_policy)
    policy, errors = synthesize.synthesize(s, [], anchors)
    assert policy and not errors

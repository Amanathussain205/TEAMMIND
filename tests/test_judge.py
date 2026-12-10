"""Judge scoring logic: verdicts from the model -> scores in code.

No judge model is called here (the verdicts are written by hand), so these tests are free.
"""

from eval.judge import (
    ClaimVerdict,
    CorrectnessVerdict,
    FactVerdict,
    FaithfulnessVerdict,
    score_correctness,
    score_faithfulness,
)
from eval.run_eval import score

FACTS = ["app down", "data lost", "4 hours"]


def verdict(*present: bool, contradicts: bool = False, facts: list[str] = FACTS) -> CorrectnessVerdict:
    return CorrectnessVerdict(
        facts=[FactVerdict(fact=f, present=p) for f, p in zip(facts, present)],
        contradicts_reference=contradicts,
        reason="test",
    )


def test_all_facts_present_is_correct():
    result = score_correctness(verdict(True, True, True), FACTS)
    assert result.correct and result.key_fact_recall == 1.0 and result.missing_facts == []


def test_one_missing_fact_is_not_correct():
    result = score_correctness(verdict(True, False, True), FACTS)
    assert not result.correct
    assert result.missing_facts == ["data lost"]
    assert result.key_fact_recall == 0.667


def test_contradiction_fails_even_with_all_facts():
    assert not score_correctness(verdict(True, True, True, contradicts=True), FACTS).correct


def test_reordered_facts_are_matched_by_text():
    reordered = verdict(True, True, False, facts=["4 hours", "app down", "data lost"])
    result = score_correctness(reordered, FACTS)
    assert result.missing_facts == ["data lost"]


def test_fact_the_model_dropped_counts_as_missing():
    result = score_correctness(verdict(True, True, facts=FACTS[:2]), FACTS)
    assert result.missing_facts == ["4 hours"] and not result.correct


def test_faithfulness_counts_unsupported_claims():
    v = FaithfulnessVerdict(
        claims=[ClaimVerdict(claim="P1 = app down", supported=True),
                ClaimVerdict(claim="fix in 4 hours", supported=True),
                ClaimVerdict(claim="CTO is paged", supported=False)],
        reason="test",
    )
    result = score_faithfulness(v)
    assert result.faithfulness == 0.667 and not result.faithful
    assert result.unsupported_claims == ["CTO is paged"]


def test_answer_without_claims_has_no_faithfulness_score():
    result = score_faithfulness(FaithfulnessVerdict(claims=[], reason="none"))
    assert result.faithfulness is None and result.faithful


def test_fallback_answer_is_never_judged_and_never_correct():
    row = {"target_collection": "dev", "asker_team": "dev", "type": "in_scope", "question": "q",
           "gold_answer": "g", "key_facts": ["two weeks"], "acceptable_sources": ["a.docx"]}
    record = score(row, "I don't have that information.", False, [], {}, {}, use_judge=True)
    assert record["correct"] is False and record["judge_correct"] is False
    assert record["faithfulness"] is None


def test_opus_is_locked_unless_allowed(monkeypatch):
    import pytest

    from app.core.config import settings
    from eval.judge import check_model_allowed

    monkeypatch.setattr(settings, "allow_opus", False)
    for model in ["anthropic/claude-opus-5.5", "anthropic/claude-opus-5.5:batch", "Claude-OPUS-5"]:
        with pytest.raises(PermissionError):
            check_model_allowed(model)
    check_model_allowed("anthropic/claude-sonnet-5.5")  # not locked
    monkeypatch.setattr(settings, "allow_opus", True)
    check_model_allowed("anthropic/claude-opus-5.5")  # unlocked for the final run

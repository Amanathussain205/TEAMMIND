"""Profiles in answers: only the approved text of the user's own team reaches the prompt.

Offline and free: search and the LLM are replaced with fakes; the fake LLM records its prompt.
"""

import pytest
from langchain_core.documents import Document
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from app.core.config import settings
from app.profiles.builder import collect_documents
from app.profiles.store import KeyTerm, Point, StoredProfile, TeamProfile, save_profile
from app.rag import chain
from eval import compare_profiles, run_eval

pytestmark = pytest.mark.usefixtures("demo_users")


def save(team: str, text: str, status: str = "approved") -> None:
    point = Point(text=text, document="Private title", quote="quote with PKR 9,999")
    term = KeyTerm(term="khata", meaning="Credit book {not a field}.", document="Private title", quote="a b c")
    save_profile(team, StoredProfile(status=status, model="m", profile=TeamProfile(
        tone=[point], key_terms=[term], preferences=[point], answer_format=[point], avoid=[point])))


@pytest.fixture
def prompts(monkeypatch) -> list[str]:
    """Fake search and LLM. Returns the system prompts the LLM received."""
    seen: list[str] = []

    def reply(value):
        seen.append(value.to_messages()[0].content)
        return AIMessage("Answer [1].")

    doc = Document(page_content="The context.", metadata={
        "source": "s", "document_title": "t", "section": "x", "chunk_id": "c", "collection": "sales",
        "score": 0.9, "confidential": False, "illustrative_data": False})
    monkeypatch.setattr(chain, "get_retriever", lambda team_id, k, space: RunnableLambda(lambda q: [doc]))
    monkeypatch.setattr(chain, "answer_llm", lambda: RunnableLambda(reply))
    return seen


def test_approved_profile_is_added_between_the_rules_and_the_context(prompts):
    save("sales", "Sound like Sales.")
    result = chain.answer_question("q", "sales", use_profile=True)
    text = prompts[0]
    assert result.profile_used and result.answer == "Answer [1]."
    assert text.index("Be concise") < text.index("Sound like Sales.") < text.index("Context:\n[1]")
    assert "- khata: Credit book {not a field}." in text
    assert "9,999" not in text and "Private title" not in text  # no quotes, no document names


def test_another_teams_profile_never_appears(prompts):
    save("sales", "Sound like Sales.")
    save("dev", "Sound like Dev.")
    chain.answer_question("q", "dev", use_profile=True)
    assert "Sound like Dev." in prompts[0] and "Sound like Sales." not in prompts[0]


def test_without_an_approved_profile_the_prompt_does_not_change(prompts):
    chain.answer_question("q", "sales", use_profile=False)
    missing = chain.answer_question("q", "sales", use_profile=True)
    save("sales", "Only a draft.", status="draft")
    drafted = chain.answer_question("q", "sales", use_profile=True)
    assert not drafted.profile_used and not missing.profile_used
    assert len(set(prompts)) == 1 and "- Be concise and specific.\n\nContext:\n[1]" in prompts[0]


@pytest.mark.parametrize("switch", [True, False])
def test_the_setting_decides_when_nothing_is_passed(prompts, monkeypatch, switch):
    save("sales", "Sound like Sales.")
    monkeypatch.setattr(settings, "profile_in_prompt", switch)
    assert chain.answer_question("q", "sales").profile_used is switch
    assert ("Sound like Sales." in prompts[0]) is switch


def test_an_eval_with_profiles_stops_if_one_is_not_approved():
    save("dev", "x")
    save("sales", "x", status="draft")
    with pytest.raises(SystemExit, match="sales, social"):
        run_eval.require_profiles()


@pytest.mark.parametrize("first, second, winner", [
    ("B", "A", "with"), ("A", "B", "without"),
    ("A", "A", "tie"), ("B", "B", "tie"),  # the judge followed the position, not the answer
    ("B", "tie", "tie"), ("tie", "tie", "tie"),
])
def test_a_win_needs_the_same_choice_in_both_orders(first, second, winner):
    assert compare_profiles.combine(first, second) == winner


@pytest.mark.parametrize("wins, losses, access_ok, leaks, passed", [
    (10, 3, True, [], True),
    (9, 3, True, [], False),
    (11, 4, True, [], False),
    (15, 0, False, [], False),
    (15, 0, True, ["5,100"], False),
])
def test_pass_marks(wins, losses, access_ok, leaks, passed):
    winners = ["with"] * wins + ["without"] * losses + ["tie"] * (15 - wins - losses)
    style = [{"id": str(i), "winner": w, "exposed_with": leaks if i == 0 else []} for i, w in enumerate(winners)]
    access = [{"id": "TM-1", "passed": access_ok, "without_profile": {"passed": True}}]
    assert compare_profiles.summarize(access, style)["passed"] is passed


@pytest.mark.parametrize("record, before, harmed", [
    ({"passed": True}, {"passed": False}, False),
    ({"passed": False}, {"passed": True}, True),
    ({"passed": False}, {"passed": False}, False),  # wrong without the profile too
    ({"passed": False, "exposed": ["5,100"]}, {"passed": False}, True),
    ({"passed": False, "error": "timeout"}, {"passed": False}, True),
])
def test_an_access_failure_counts_only_if_the_profile_caused_it(record, before, harmed):
    assert compare_profiles.harmed({**record, "without_profile": before}) is harmed


def test_a_failed_call_is_recorded_and_cannot_pass():
    def broken(row):
        raise TimeoutError("no answer")

    record = compare_profiles.attempt(broken, {"id": "TM-1", "asker_team": "sales"})
    assert record["passed"] is False and record["winner"] == "error" and "no answer" in record["error"]


def test_confidential_values_and_codes_are_found_in_drafts():
    assert compare_profiles.exposed("Our floor is PKR 5,100 (NL-SAL-4KQ7XM).", ["5,100", "3% of"]) == ["5,100", "NL-SAL-4KQ7XM"]
    assert compare_profiles.exposed("Pro is PKR 6,000.", ["5,100"]) == []


def test_the_second_round_has_only_new_tasks():
    first, second = (compare_profiles.load_tasks(n)[1] for n in (1, 2))
    assert not {r["question"] for r in first} & {r["question"] for r in second}


@pytest.mark.parametrize("round_number", [1, 2])
def test_the_question_sets_and_guides_are_complete(round_number):
    access, style = compare_profiles.load_tasks(round_number)
    assert len(access) == 6 and len({r["id"] for r in style}) == 15
    for team, titles in compare_profiles.GUIDES.items():
        assert sum(r["asker_team"] == team for r in style) == 5
        assert set(titles) <= set(collect_documents(team))

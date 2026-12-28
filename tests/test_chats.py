"""Saved chats, live typing, follow-ups, feedback, Word export, voice and the demo limits. Offline and free."""

from io import BytesIO

import docx
import pytest
from langchain_core.language_models import FakeListChatModel

from app.api import chat as chat_api
from app.core import limits
from app.core.config import settings
from app.core.database import MessageRow, get_session
from app.rag import chain, voice
from app.rag.chain import NO_ANSWER
from app.rag.followup import language_of, needs_rewrite, standalone_question
from tests.helpers import add_document, clear_caches, client, events, headers, use_temporary_index, visitor

pytestmark = pytest.mark.usefixtures("quick_demo_users")


@pytest.fixture
def model(tmp_path, monkeypatch):
    """The real search over a small temporary index, with a scripted answering model."""
    use_temporary_index(tmp_path, monkeypatch)
    monkeypatch.setattr(chain, "SCORE_THRESHOLD", -1.0)  # fake embeddings have no meaning
    add_document("sales", "Prices.docx", ("Heading 2", "Plans"), ("Normal", "The Pro plan costs PKR 6,000 per month."))
    add_document("dev", "Secrets.docx", ("Heading 2", "Budget"), ("Normal", "The contingency is PKR 90,000."))

    prompts: list[str] = []

    class Scripted(FakeListChatModel):
        def _call(self, messages, *args, **kwargs):
            prompts.append("\n".join(str(m.content) for m in messages))
            return super()._call(messages, *args, **kwargs)

        def _stream(self, messages, *args, **kwargs):
            prompts.append("\n".join(str(m.content) for m in messages))
            yield from super()._stream(messages, *args, **kwargs)

    def script(*answers: str) -> list[str]:
        fake = Scripted(responses=list(answers))
        monkeypatch.setattr(chain, "answer_llm", lambda: fake)
        return prompts

    yield script
    clear_caches()


def ask(who: dict, question: str, chat_id: int | None = None):
    return client.post("/chat/stream", json={"question": question, "chat_id": chat_id}, headers=who)


# ---- live typing ----

def test_answer_arrives_in_pieces_and_is_saved_with_its_passage(model):
    model("Pro costs PKR 6,000 per month. [1]")
    who = headers("ayesha")
    got = events(ask(who, "What does Pro cost?"))
    assert [e["step"] for e in got if e["type"] == "step"] == ["understand", "search", "read"]
    text = "".join(e["text"] for e in got if e["type"] == "text")
    done = got[-1]
    assert text == done["result"]["answer"] == "Pro costs PKR 6,000 per month. [1]"
    source = done["result"]["sources"][0]
    assert source["quote"] == "The Pro plan costs PKR 6,000 per month."
    assert source["passage_section"] == "Plans"
    assert done["result"]["trace"]["collections"] == ["sales", "shared"]
    saved = client.get(f"/chats/{done['chat_id']}", headers=who).json()
    assert saved["messages"][0]["result"] == done["result"]


def test_missing_answer_is_never_typed_out_and_opens_a_gap(model):
    model(NO_ANSWER)
    who = headers("ayesha")
    got = events(ask(who, "Who is the CEO?"))
    assert not [e for e in got if e["type"] == "text"]
    assert got[-1]["result"]["answered"] is False
    gaps = client.get("/gaps", headers=who).json()
    assert [(g["question"], g["times"]) for g in gaps] == [("Who is the CEO?", 1)]
    events(ask(who, "who is the CEO"))
    assert client.get("/gaps", headers=who).json()[0]["times"] == 2
    assert client.get("/gaps", headers=headers("bilal")).json() == []


def test_error_during_the_answer_is_reported_and_not_saved(model, monkeypatch):
    model("x")
    monkeypatch.setattr(chat_api, "stream_answer", lambda *a: iter(()).throw(RuntimeError("secret detail")))
    who = headers("ayesha")
    got = events(ask(who, "Hello?"))
    assert got[-1]["type"] == "error" and "secret detail" not in str(got)
    assert client.get("/chats", headers=who).json() == []


def test_model_only_sees_the_users_own_team(model):
    prompts = model("ok [1]")
    events(ask(headers("ayesha"), "What is the contingency?"))
    assert "90,000" not in "".join(prompts)


# ---- follow-ups and languages ----

def test_first_english_question_is_not_rewritten():
    assert standalone_question("What does Pro cost?", [], llm=None) == "What does Pro cost?"
    assert not needs_rewrite("What is the main hashtag and why?", [])


@pytest.mark.parametrize("question, language", [
    ("پرو پلان کی قیمت کیا ہے؟", "Urdu"), ("Pro plan ki price kya hai", "Roman Urdu"),
    ("What does Pro cost?", "English"), ("Do me a favour: list the main points", "English")])
def test_language_is_recognised(question, language):
    assert language_of(question) == language
    assert needs_rewrite(question, []) is (language != "English")


def test_follow_up_uses_the_chat_and_searches_the_full_question(model):
    prompts = model("Pro costs PKR 6,000. [1]", "What does Pro cost for 3 shops?", "PKR 18,000. [1]")
    who = headers("ayesha")
    first = events(ask(who, "What does Pro cost?"))[-1]
    second = events(ask(who, "and for 3 shops?", first["chat_id"]))[-1]
    assert "Pro costs PKR 6,000" in prompts[1]
    assert second["result"]["trace"]["query"] == "What does Pro cost for 3 shops?"
    assert second["result"]["question"] == "and for 3 shops?"
    assert second["chat_id"] == first["chat_id"]


def test_without_extras_the_prompt_is_the_evaluated_one(model):
    prompts = model("ok [1]")
    chain.answer_question("What does Pro cost?", "sales", threshold=-1.0)
    list(chain.stream_answer("What does Pro cost?", "sales"))
    assert prompts[0] == prompts[1]


def test_urdu_question_is_searched_in_english_and_answered_in_urdu(model):
    prompts = model("What does Pro cost?", "6,000 [1]")
    done = list(chain.stream_answer("پرو کی قیمت کیا ہے؟", "sales"))[-1]["result"]
    assert done.trace.query == "What does Pro cost?"
    assert "Write the answer in Urdu" in prompts[-1]


# ---- what to ask next ----

def test_next_questions_use_only_the_cited_documents_and_are_made_once(model, monkeypatch):
    model("Pro costs PKR 6,000 per month. [1]")
    who, seen = headers("ayesha"), []
    message = events(ask(who, "What does Pro cost?"))[-1]["message_id"]

    def suggest(question, answer, documents, llm):
        seen.append(documents)
        return ["What does Pro include?"]
    monkeypatch.setattr(chat_api, "next_questions", suggest)
    for _ in range(2):
        assert client.post(f"/messages/{message}/next", headers=who).json() == ["What does Pro include?"]
    assert len(seen) == 1 and "6,000" in seen[0][0] and "90,000" not in str(seen)
    assert client.post(f"/messages/{message}/next", headers=headers("kamran")).status_code == 404


def test_no_next_questions_after_a_missing_answer_or_a_failure(model, monkeypatch):
    model(NO_ANSWER, "Pro costs PKR 6,000. [1]")
    who = headers("ayesha")
    tried = []
    monkeypatch.setattr(chat_api, "next_questions", lambda *a: tried.append(1) or 1 / 0)
    for question in ("Who is the CEO?", "What does Pro cost?"):
        message = events(ask(who, question))[-1]["message_id"]
        response = client.post(f"/messages/{message}/next", headers=who)
        assert (response.status_code, response.json()) == (200, [])
        client.post(f"/messages/{message}/next", headers=who)
    assert len(tried) == 1  # asking again never pays for a second AI call


# ---- privacy of saved chats ----

def test_nobody_else_can_open_change_or_continue_a_chat(model):
    model("ok [1]")
    done = events(ask(headers("ayesha"), "What does Pro cost?"))[-1]
    for other in ("kamran", "bilal"):  # same team, other team
        who = headers(other)
        assert client.get("/chats", headers=who).json() == []
        assert client.get(f"/chats/{done['chat_id']}", headers=who).status_code == 404
        assert client.delete(f"/chats/{done['chat_id']}", headers=who).status_code == 404
        assert ask(who, "and?", done["chat_id"]).status_code == 404
        assert client.get(f"/messages/{done['message_id']}/docx", headers=who).status_code == 404
        assert client.post(f"/messages/{done['message_id']}/feedback", json={"rating": "up"}, headers=who).status_code == 404


def test_deleted_chat_is_really_gone(model):
    model("ok [1]")
    who = headers("ayesha")
    done = events(ask(who, "What does Pro cost?"))[-1]
    assert client.delete(f"/chats/{done['chat_id']}", headers=who).status_code == 204
    assert client.get(f"/chats/{done['chat_id']}", headers=who).status_code == 404
    with get_session() as session:
        assert session.get(MessageRow, done["message_id"]) is None


@pytest.mark.parametrize("path", ["/chats", "/gaps", "/requests", "/preferences", "/profile", "/documents",
                                  "/insights/compare", "/insights/timeline", "/insights/conflicts"])
def test_everything_needs_a_login(path):
    assert client.get(path).status_code == 401


# ---- feedback, preferences, Word ----

def test_feedback_is_stored_and_can_be_taken_back(model):
    model("ok [1]")
    who = headers("ayesha")
    done = events(ask(who, "What does Pro cost?"))[-1]
    for rating in ("down", None):
        assert client.post(f"/messages/{done['message_id']}/feedback", json={"rating": rating}, headers=who).status_code == 204
        assert client.get(f"/chats/{done['chat_id']}", headers=who).json()["messages"][0]["rating"] == rating


def test_preferences_shape_only_their_owners_answers(model):
    prompts = model("ok [1]")
    who = headers("ayesha")
    saved = client.post("/preferences", json={"text": "Use short bullet points"}, headers=who).json()
    events(ask(who, "What does Pro cost?"))
    events(ask(headers("kamran"), "What does Pro cost?"))
    assert "Use short bullet points" in prompts[0] and "Use short bullet points" not in prompts[1]
    assert client.delete(f"/preferences/{saved[0]['id']}", headers=headers("kamran")).status_code == 404
    assert client.delete(f"/preferences/{saved[0]['id']}", headers=who).status_code == 204
    assert client.get("/preferences", headers=who).json() == []


def test_word_file_has_the_draft_without_citation_marks(model):
    model("Subject: **Your quote**\n\n- Pro: PKR 6,000 [1]\n\n| Plan | Price |\n|---|---|\n| Pro | 6,000 |\n\nBest regards")
    who = headers("ayesha")
    done = events(ask(who, "Write a follow-up email about Pro"))[-1]
    response = client.get(f"/messages/{done['message_id']}/docx", headers=who)
    document = docx.Document(BytesIO(response.content))
    text = "\n".join(p.text for p in document.paragraphs)
    assert "Subject: Your quote" in text and "[1]" not in text and "**" not in text
    assert text.endswith("Sources\nPrices")
    assert [c.text for c in document.tables[0].rows[1].cells] == ["Pro", "6,000"]


# ---- voice ----

def speak(who, content=b"sound", kind="audio/webm;codecs=opus"):
    return client.post("/voice/transcribe", files={"file": ("q", content, kind)}, headers=who)


def test_voice_returns_text_to_check(monkeypatch):
    calls = []
    monkeypatch.setattr(chat_api, "transcribe", lambda audio, ext, team, space: calls.append((audio, ext, team)) or "Pro ki price?")
    assert speak(headers("ayesha")).json() == {"text": "Pro ki price?"}
    assert calls == [(b"sound", "webm", "sales")]


def test_bad_recordings_are_rejected(monkeypatch):
    monkeypatch.setattr(chat_api, "transcribe", lambda *a: "")
    monkeypatch.setattr(chat_api, "MAX_AUDIO_BYTES", 5)
    who = headers("ayesha")
    assert speak(who, kind="text/html").status_code == 415
    assert speak(who, b"too long").status_code == 413
    assert speak(who, b"").status_code == 422
    assert speak(who).status_code == 422  # nothing was said


def test_voice_call_gives_languages_and_team_words(monkeypatch):
    sent = {}

    class Fake:
        class audio:
            class transcriptions:
                @staticmethod
                def create(**kwargs):
                    sent.update(kwargs)
                    return type("Result", (), {"text": " hello "})()

    monkeypatch.setattr(voice, "_client", lambda: Fake)
    assert voice.transcribe(b"x", "webm", "sales") == "hello"
    assert sent["languages"] == ["en", "ur"] and "ShelfSense" in sent["keywords"]


# ---- the public demo ----

@pytest.fixture
def demo(monkeypatch):
    monkeypatch.setattr(settings, "demo_login", True)


def test_nobody_enters_without_an_account(demo, monkeypatch):
    assert client.post("/auth/demo", json={"user_id": "ayesha"}).status_code in (404, 405)
    assert client.get("/auth/options").json().keys() == {"accounts", "email", "google"}  # no demo people
    monkeypatch.setattr(settings, "demo_login", False)
    old = headers("ayesha")
    monkeypatch.setattr(settings, "demo_login", True)
    assert client.get("/auth/me", headers=old).status_code == 401  # not even with a valid older login


def test_public_demo_password_gives_no_unlimited_account(demo):
    body = {"username": "ayesha", "password": settings.demo_password}
    assert client.post("/auth/login", data=body).status_code == 404


def test_two_visitors_never_see_each_other(demo, model):
    model("ok [1]")
    one, two = visitor("ayesha"), visitor("ayesha")
    done = events(ask(one, "What does Pro cost?"))[-1]
    assert client.get(f"/chats/{done['chat_id']}", headers=two).status_code == 404
    assert client.get("/chats", headers=two).json() == []
    back = visitor("ayesha", current=visitor("bilal", current=one))  # the same visitor changes person and back
    assert len(client.get("/chats", headers=back).json()) == 1


def test_daily_limits(demo, model, monkeypatch):
    model("ok [1]")
    monkeypatch.setattr(settings, "limit_space", 2)
    monkeypatch.setattr(settings, "limit_address", 3)
    who = visitor("ayesha")
    assert [ask(who, "Pro?").status_code for _ in range(3)] == [200, 200, 429]
    other = visitor("ayesha")  # a new space does not reset the address
    assert [ask(other, "Pro?").status_code for _ in range(2)] == [200, 429]


def test_site_limit_and_normal_accounts(demo, model, monkeypatch):
    model("ok [1]")
    monkeypatch.setattr(settings, "limit_site", 1)
    assert [ask(visitor("ayesha"), "Pro?").status_code for _ in range(2)] == [200, 429]
    monkeypatch.setattr(settings, "demo_login", False)
    assert [ask(headers("ayesha"), "Pro?").status_code for _ in range(3)] == [200] * 3


def test_failed_limit_check_counts_nothing(monkeypatch):
    limits._add("site", 1, 3, "stop")
    with pytest.raises(limits.LimitReached):
        limits._add("site", 5, 3, "stop")
    limits._add("site", 2, 3, "stop")



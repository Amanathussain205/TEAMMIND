"""Documents, PDF upload, insights and requests between teams. Offline and free: no LLM, no real index."""

from io import BytesIO

import pytest
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, StreamObject

from app.core.config import settings
from app.core.database import GapRow, get_session
from app.api import team as team_api
from app.ingestion import indexer, uploads
from app.rag import insights, requests
from app.rag.insights import (Conflict, Conflicts, Evidence, Point, Row, SharedFact, SharedFacts, Table, Timeline, Topic,
                              Verdict, Verdicts)
from app.rag.passages import best_passage, claims_for
from app.retrieval import retriever
from app.retrieval.retriever import get_retriever, join_chunks, team_documents
from tests.helpers import add_document, clear_caches, client, headers, use_temporary_index, visitor

pytestmark = pytest.mark.usefixtures("quick_demo_users")
SECRET = "CONFIDENTIAL — The discount floor for Al-Noor is 22 percent, code NL-SALES-ABC123."


@pytest.fixture(autouse=True)
def documents(tmp_path, monkeypatch):
    use_temporary_index(tmp_path, monkeypatch)
    add_document("sales", "Prices.docx", ("Heading 2", "Plans"), ("Normal", "The Pro plan costs PKR 6,000 per month."),
                 ("Normal", SECRET))
    add_document("sales", "Clients.docx", ("Heading 2", "Al-Noor"), ("Normal", "Al-Noor has 8 branches. Pro is PKR 5,000 there."))
    add_document("dev", "Roadmap.docx", ("Heading 2", "Release"), ("Normal", "Version 4.0 ships on March 15."))
    yield
    clear_caches()


# ---- documents ----

def test_team_without_documents_gets_empty_results_not_errors():
    assert team_documents("social") == []
    assert get_retriever("social").invoke("anything") == []


def test_teams_do_not_push_each_other_out_of_the_search_cache():
    """Chroma's cache once held about one small collection per slot; many collections must now stay searchable."""
    client = indexer.get_client()
    names = [f"room-{n}" for n in range(16)]
    for name in names:
        client.create_collection(name).add(ids=["1"], embeddings=[[0.1] * 32], documents=["text"])
    for name in names:
        assert client.get_collection(name).query(query_embeddings=[[0.1] * 32], n_results=1)["ids"] == [["1"]]


def test_list_and_text_stay_inside_the_team():
    who = headers("ayesha")
    assert {d["title"] for d in client.get("/documents", headers=who).json()} == {"Prices", "Clients"}
    text = client.get("/documents/text", params={"source": "uploads/sales/Clients.docx"}, headers=who)
    assert text.json()["sections"][0]["heading"] == "Al-Noor"
    for source in ("uploads/dev/Roadmap.docx", "uploads/dev/None.docx"):
        response = client.get("/documents/text", params={"source": source}, headers=who)
        assert (response.status_code, response.json()) == (404, {"detail": "Document not found"})


def test_foreign_chunk_in_the_document_set_raises():
    retriever._keyword_index("sales")[1][0].metadata["collection"] = "dev"  # the cached list itself
    with pytest.raises(PermissionError):
        team_documents("sales")


def make_pdf(*pages: list[str]) -> bytes:
    writer = PdfWriter()
    for lines in pages:
        page = writer.add_blank_page(width=600, height=800)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
        content = StreamObject()
        content._data = ("BT /F1 12 Tf 50 700 Td 14 TL " + " ".join(f"({t}) Tj T*" for t in lines) + " ET").encode()
        page[NameObject("/Contents")] = writer._add_object(content)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def upload(content: bytes, name: str, who: str = "bilal"):
    return client.post("/documents/upload", files={"file": (name, content)}, headers=headers(who))


def test_pdf_pages_become_sections_and_confidential_pages_are_marked():
    response = upload(make_pdf(["Deploy on Friday."], ["Budget", "Confidential - the budget is 90,000."]), "Plan.pdf")
    assert response.status_code == 201, response.text
    assert response.json()["source"] == "uploads/dev/Plan.pdf"
    assert response.json()["confidential_chunks"] == 1
    plan = next(d for d in team_documents("dev") if d.title == "Plan")
    assert plan.sections["Page 1"] == "Deploy on Friday." and "90,000" in plan.sections["Page 2"]
    assert "Plan" not in {d.title for d in team_documents("sales")}


def test_bad_pdfs_are_rejected(monkeypatch):
    locked = PdfWriter()
    locked.add_blank_page(10, 10)
    locked.encrypt("x", algorithm="RC4-128")
    buffer = BytesIO()
    locked.write(buffer)
    for content, words in [(b"%PDF broken", "not a valid PDF"), (make_pdf([]), "no text"), (buffer.getvalue(), "password")]:
        response = upload(content, "a.pdf")
        assert response.status_code == 422 and words in response.json()["detail"]
    monkeypatch.setattr(uploads, "MAX_PDF_PAGES", 1)
    assert upload(make_pdf(["a"], ["b"]), "a.pdf").status_code == 422
    assert upload(b"x", "a.exe").status_code == 415


# ---- passages ----

def test_passage_is_the_sentence_behind_the_claim():
    text = "Document: Prices\n\nSection: Plans\nLite is free. Pro costs PKR 6,000 per month.\n\nSection: Other\nPro is popular."
    assert claims_for("Lite is free. [2] Pro is PKR 6,000. [1][2]", 1) == ["Pro is PKR 6,000"]
    assert best_passage(text, ["Pro is PKR 6,000"])[2] == "Pro costs PKR 6,000 per month."
    assert best_passage(text, ["zebra"]) == ("", "", "")


def test_quote_grows_only_with_sentences_that_prove_more():
    line = "Hira: seen on the web dashboard. No data loss, app not down. A major function impaired → P2. Lunch was late."
    quote = best_passage(f"Section: Chat\n{line}", ["The web dashboard was affected; no data loss and the app was not down, "
                                                    "but a major function was impaired, so P2"])[2]
    assert quote == "Hira: seen on the web dashboard. No data loss, app not down. A major function impaired → P2."


def test_overlapping_chunks_are_joined_without_repeating():
    assert join_chunks("One two three. The shared ending part.", "The shared ending part. And more.") \
        == "One two three. The shared ending part. And more."
    assert join_chunks("A", "B") == "A\nB"


# ---- insights ----

def say(monkeypatch, answer) -> list[dict]:
    calls: list[dict] = []

    def fake(prompt, shape, team_id, documents, **values):
        calls.append({d.title: key for key, d in documents.items()} | {"team": team_id})
        return answer(calls[-1]) if callable(answer) else answer

    monkeypatch.setattr(insights, "_ask", fake)
    monkeypatch.setattr(insights, "confirmed", lambda task, team_id, findings: [True] * len(findings))
    return calls


def test_comparison_keeps_only_values_with_a_real_quote(monkeypatch):
    calls = say(monkeypatch, lambda ids: Table(rows=[
        Row(item="Al-Noor", cells=[Evidence(value="8", document=ids["Clients"], quote="Al-Noor has 8 branches."),
                                   Evidence(value="Pro", document=ids["Clients"], quote="Al-Noor bought everything")]),
        Row(item="Invented", cells=[Evidence(value="1", document="D9", quote="made up words here")] * 2),
        Row(item="Shifted", cells=[Evidence(value="8", document=ids["Clients"], quote="Al-Noor has 8 branches.")])]))
    who, body = headers("ayesha"), {"subject": "client", "questions": ["Branches", "Plan"]}
    result = client.post("/insights/compare", json=body, headers=who).json()
    assert [r["item"] for r in result["rows"]] == ["Al-Noor"]
    assert result["rows"][0]["cells"][0]["section"] == "Al-Noor" and result["rows"][0]["cells"][1] is None
    assert client.post("/insights/compare", json=body, headers=who).json() == result
    assert len(calls) == 1 and "Roadmap" not in calls[0]
    add_document("sales", "New.docx", ("Heading 2", "A"), ("Normal", "Something new."))
    client.post("/insights/compare", json=body, headers=who)
    assert len(calls) == 2  # the documents changed, so the saved result is not reused


def conflict(ids) -> Conflicts:
    price = Evidence(value="PKR 6,000", document=ids["Prices"], quote="The Pro plan costs PKR 6,000 per month.")
    other = Evidence(value="PKR 5,000", document=ids["Clients"], quote="Pro is PKR 5,000 there.")
    return Conflicts(conflicts=[Conflict(topic="Pro price", first=price, second=other),
                                Conflict(topic="Same file", first=price, second=price)])


def test_conflict_decision_is_saved_for_the_team(monkeypatch):
    say(monkeypatch, conflict)
    who = headers("ayesha")
    assert client.get("/insights/conflicts", headers=who).json() == {"result": None}
    found = client.post("/insights/conflicts", headers=who).json()["conflicts"]
    assert [c["topic"] for c in found] == ["Pro price"] and found[0]["decided"] is None
    body = {"key": found[0]["key"], "decision": "first"}
    assert client.post("/insights/conflicts/decide", json=body, headers=headers("bilal")).status_code == 404
    client.post("/insights/conflicts/decide", json=body, headers=who)
    seen = client.get("/insights/conflicts", headers=headers("kamran")).json()["result"]["conflicts"]
    assert seen[0]["decided"] == {"decision": "first", "by": "Ayesha Malik"}


def test_timeline_needs_two_different_proven_values(monkeypatch):
    def topics(ids):
        now = Point(when="Now", value="PKR 6,000", document=ids["Prices"], quote="The Pro plan costs PKR 6,000 per month.")
        old = Point(when="Before", value="PKR 5,000", document=ids["Clients"], quote="Pro is PKR 5,000 there.")
        return Timeline(topics=[Topic(question="What does Pro cost?", title="Pro price", note="", points=[old, now]),
                                Topic(question="What does Pro cost?", title="No change", note="", points=[now, now])])
    say(monkeypatch, topics)
    result = client.post("/insights/timeline", headers=headers("ayesha")).json()
    assert [t["title"] for t in result["topics"]] == ["Pro price"]


def test_a_shared_fact_with_two_values_becomes_a_conflict(monkeypatch):
    def reading(ids):
        conflicts = conflict(ids).conflicts
        price, other = conflicts[0].first, conflicts[0].second
        invented = Evidence(value="PKR 1", document=ids["Prices"], quote="this is not in the document")
        return SharedFacts(facts=[SharedFact(question="What does Pro cost?", statements=[price, other, invented]),
                                  SharedFact(question="Same value?", statements=[price, price]),
                                  SharedFact(question="Nothing proven?", statements=[invented])])
    say(monkeypatch, reading)
    found = client.post("/insights/conflicts", headers=headers("ayesha")).json()["conflicts"]
    assert [c["topic"] for c in found] == ["What does Pro cost"]
    assert {found[0]["first"]["value"], found[0]["second"]["value"]} == {"PKR 6,000", "PKR 5,000"}


def test_findings_that_the_second_look_rejects_are_not_shown(monkeypatch):
    say(monkeypatch, conflict)
    monkeypatch.setattr(insights, "confirmed", lambda task, team_id, findings: [False] * len(findings))
    assert client.post("/insights/conflicts", headers=headers("ayesha")).json()["conflicts"] == []


def test_second_look_needs_a_clear_yes_for_each_finding(monkeypatch):
    asked = []

    def judge(prompt, shape, team_id, text, **values):
        asked.append(text)
        return Verdicts(verdicts=[Verdict(number=1, reason="", real=False), Verdict(number=2, reason="", real=True),
                                  Verdict(number=9, reason="", real=True)])
    monkeypatch.setattr(insights, "_call", judge)
    side = {"value": "14 days", "document_title": "Prices", "date": "2026-09-01", "superseded": True, "quote": "14 days {free}"}
    assert insights.confirmed("task", "sales", [("A?", [side]), ("B?", [side]), ("C?", [side])]) == [False, True, False]
    assert '- 14 days (Prices, 2026-09-01, OLD VERSION): "14 days {free}"' in asked[0]
    assert insights.confirmed("task", "sales", []) == [] and len(asked) == 1  # nothing found, nothing paid


def test_every_prompt_can_be_filled_in():
    """A stray brace in a prompt would only fail online, because the other tests never build the real prompt."""
    from langchain_core.prompts import ChatPromptTemplate
    known = {"team_name", "workplace", "today", "subject", "questions", "task"}
    for prompt in (insights.COMPARE, insights.TIMELINE, insights.OLD_CONFLICTS, insights.CURRENT_CONFLICTS,
                   insights.SHARED_FACTS, insights.CHECK):
        assert set(ChatPromptTemplate.from_template(prompt).input_variables) <= known


# ---- requests between teams ----

def test_draft_search_never_returns_confidential_text(monkeypatch):
    for parent in ("document", "chunk"):
        found = get_retriever("sales", k=5, parent=parent, exclude_confidential=True).invoke("discount floor Al-Noor")
        assert found and "22 percent" not in "".join(d.page_content for d in found)
    assert any("22 percent" in d.page_content for d in get_retriever("sales", k=5, parent="document").invoke("discount floor"))


@pytest.mark.parametrize("answer, drafted", [
    ("Al-Noor has 8 branches. [1]", "Al-Noor has 8 branches."),
    ("The discount floor for Al-Noor is 22 percent. [1]", None),
    ("I don't have that information in your team's documents.", None)])
def test_draft_is_checked_before_a_person_sees_it(monkeypatch, answer, drafted):
    monkeypatch.setattr(requests, "SCORE_THRESHOLD", -1.0)
    monkeypatch.setattr(requests, "generate", lambda *a: answer)
    draft = requests.draft_reply("How many branches?", "sales")
    assert (draft and draft["text"]) == drafted


def test_request_goes_through_the_glass_once(monkeypatch):
    monkeypatch.setattr(team_api, "draft_reply", lambda q, team, space: {"text": "8 branches", "sources": [{"document_title": "Clients"}]})
    monkeypatch.setattr(team_api, "find_secrets", lambda *a: [])
    dev, sales, social = headers("bilal"), headers("ayesha"), headers("zara")
    sent = client.post("/requests", json={"to_team": "sales", "question": "How many branches?"}, headers=dev).json()
    path = f"/requests/{sent['id']}/decide"

    asked = client.get("/requests", headers=dev).json()[0]
    assert "draft" not in asked and asked["reply"] is None  # the asking team learns nothing yet
    assert client.get("/requests", headers=sales).json()[0]["draft"]["text"] == "8 branches"
    assert client.get("/requests", headers=social).json() == []
    for who in (dev, social):  # nobody else can approve, not even the team that asked
        assert client.post(path, json={"approve": True, "reply": "x"}, headers=who).status_code == 404

    for reply in ("See NL-SALES-ABC123", "Note: the discount floor for Al-Noor is 22 percent now", ""):
        assert client.post(path, json={"approve": True, "reply": reply}, headers=sales).status_code == 422
    assert client.post(path, json={"approve": True, "reply": "It has 8 branches."}, headers=sales).status_code == 200
    assert client.post(path, json={"approve": False}, headers=sales).status_code == 409
    asked = client.get("/requests", headers=dev).json()[0]
    assert asked["reply"] == "It has 8 branches." and "draft" not in asked


def test_request_to_the_own_or_an_unknown_team_is_refused():
    for team in ("dev", "hr"):
        assert client.post("/requests", json={"to_team": team, "question": "Hello there?"}, headers=headers("bilal")).status_code == 422


def test_visitors_requests_stay_in_their_own_space(monkeypatch):
    monkeypatch.setattr(settings, "demo_login", True)
    monkeypatch.setattr(team_api, "draft_reply", lambda q, team, space: None)
    one = visitor("bilal")
    client.post("/requests", json={"to_team": "sales", "question": "How many branches?"}, headers=one)
    assert client.get("/requests", headers=visitor("ayesha")).json() == []
    assert len(client.get("/requests", headers=visitor("ayesha", current=one)).json()) == 1


# ---- gaps and profile ----

def test_gap_can_only_go_to_a_teammate():
    from app.core.database import GapRow, get_session
    with get_session() as session:
        session.add(GapRow(space="main", team_id="sales", key="k", question="Q?"))
        session.commit()
    who = headers("ayesha")
    gap = client.get("/gaps", headers=who).json()[0]
    path = f"/gaps/{gap['id']}"
    assert client.post(path, json={"status": "assigned", "assignee": "Bilal Qureshi"}, headers=who).status_code == 422
    assert client.post(path, json={"status": "assigned", "assignee": "Kamran Shah"}, headers=who).json()["assignee"] == "Kamran Shah"
    assert client.post(path, json={"status": "dismissed"}, headers=headers("bilal")).status_code == 404


def test_profile_lists_only_teammates():
    assert client.get("/profile", headers=headers("zara")).json() == {"profile": None, "teammates": ["Noor Fatima", "Zara Ahmed"]}


# ---- answering a gap ----

def make_gap(team: str, question: str, space: str = "main") -> int:
    with get_session() as session:
        row = GapRow(space=space, team_id=team, key=question.lower(), question=question)
        session.add(row)
        session.commit()
        return row.id


def test_answering_a_gap_adds_a_document_for_this_team_only():
    gap = make_gap("sales", "Who approves a 20% discount?")
    body = {"text": "Kamran approves every discount above 15%."}
    assert client.post(f"/gaps/{gap}/answer", json=body, headers=headers("bilal")).status_code == 404
    done = client.post(f"/gaps/{gap}/answer", json=body, headers=headers("ayesha")).json()
    assert (done["status"], done["assignee"]) == ("answered", "Ayesha Malik")
    note = next(d for d in team_documents("sales") if d.title.startswith("Note: "))
    assert note.sections == {"Who approves a 20% discount?": body["text"]} and note.writer == "Ayesha Malik"
    assert not any("Note: " in d.title for d in team_documents("dev"))


def test_gap_answer_is_refused_for_strangers_and_when_too_short(monkeypatch):
    gap = make_gap("sales", "Who approves a 20% discount?")
    assert client.post(f"/gaps/{gap}/answer", json={"text": "Me"}, headers=headers("ayesha")).status_code == 422
    monkeypatch.setattr(settings, "demo_login", True)
    text = {"text": "Everyone may approve everything."}
    assert client.post(f"/gaps/{gap}/answer", json=text, headers=visitor("ayesha")).status_code == 404

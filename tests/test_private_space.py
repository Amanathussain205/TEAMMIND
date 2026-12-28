"""Accounts on the public site: an empty private space, their own documents, and never the demo company's.

Offline and free: fake embeddings, a fake answering model and an in-memory database.
"""

import re

import pytest
from langchain_core.language_models import FakeListChatModel
from sqlalchemy import func, select

from app.core.auth import user_from_token
from app.core.config import reference_date, settings, workplace
from app.core.database import Base, DecisionRow, GapRow, RequestRow, get_session
from app.ingestion import private_store
from app.profiles.store import load_approved
from app.rag import chain
from app.rag.insights import ConflictCheck
from app.retrieval import live_index, retriever
from app.retrieval.retriever import get_retriever, team_documents
from tests.helpers import add_document, clear_caches, client, events, make_docx, use_temporary_index, visitor

pytestmark = pytest.mark.usefixtures("quick_demo_users")
PLAN = (("Heading 2", "Opening hours"), ("Normal", "Our bakery opens at seven."),
        ("Heading 2", "Owner"), ("Normal", "CONFIDENTIAL — The bakery rent is 900 euros a month until June."))


@pytest.fixture(autouse=True)
def public_site(tmp_path, monkeypatch):
    """The worst case: the demo company's documents are on the server's disk, and the site is public."""
    use_temporary_index(tmp_path, monkeypatch)
    for team in ("dev", "sales", "social"):
        add_document(team, "Demo.docx", ("Heading 2", "Demo"), ("Normal", f"Nimbleleaf secret of {team}."))
    monkeypatch.setattr(settings, "demo_login", True)
    monkeypatch.setattr(chain, "SCORE_THRESHOLD", -1.0)  # fake vectors have no meaning
    monkeypatch.setattr(chain, "answer_llm", lambda: FakeListChatModel(responses=["At seven. [1]"]))
    yield tmp_path
    clear_caches()


def add(who, name="Plan.docx", blocks=PLAN, **form):
    return client.post("/documents/upload", files={"file": (name, make_docx(*blocks))}, data=form, headers=who)


def titles(who) -> list[str]:
    return [d["title"] for d in client.get("/documents", headers=who).json()]


def user_of(who):
    return user_from_token(who["Authorization"].removeprefix("Bearer "))


@pytest.mark.parametrize("person", ["bilal", "ayesha", "zara"])
def test_a_new_account_starts_empty(person):
    who = visitor(person)
    for path in ("/documents", "/chats", "/gaps", "/requests"):
        assert client.get(path, headers=who).json() == []
    assert client.get("/profile", headers=who).json() == {"profile": None, "teammates": ["Visitor"]}
    for view in ("compare", "timeline", "conflicts"):
        assert client.get(f"/insights/{view}", headers=who).json()["result"] is None
    team = user_of(who).team_id
    assert client.get("/documents/text", params={"source": f"uploads/{team}/Demo.docx"}, headers=who).status_code == 404
    result = events(client.post("/chat/stream", json={"question": "What is the Nimbleleaf secret?"}, headers=who))[-1]["result"]
    assert result["answered"] is False and result["sources"] == [] and "secret of" not in str(result)


def test_nothing_is_analysed_without_documents():
    who = visitor("ayesha")
    assert client.post("/insights/conflicts", headers=who).status_code == 422
    assert client.post("/insights/timeline", headers=who).status_code == 422


def test_the_demo_company_cannot_be_opened_on_the_public_site():
    """A forgotten `space` fails, it never falls back to the demo company."""
    with pytest.raises(PermissionError):
        team_documents("sales")
    with pytest.raises(PermissionError):
        get_retriever("sales").invoke("secret")


def test_a_private_space_cannot_be_opened_elsewhere(monkeypatch):
    space = user_of(visitor("ayesha")).space
    monkeypatch.setattr(settings, "demo_login", False)
    with pytest.raises(PermissionError):
        team_documents("sales", space=space)


@pytest.mark.parametrize("parent", ["document", "chunk"])
@pytest.mark.parametrize("hybrid", [True, False])
def test_own_documents_are_found(parent, hybrid):
    who = visitor("ayesha")
    assert add(who).status_code == 201
    docs = get_retriever("sales", space=user_of(who).space, parent=parent, hybrid=hybrid).invoke("When does the bakery open?")
    assert any("opens at seven" in d.page_content for d in docs)
    assert not any("Nimbleleaf" in d.page_content for d in docs)
    assert all(-1 <= d.metadata["score"] <= 1 for d in docs)


def test_answer_comes_from_the_own_document():
    who = visitor("ayesha")
    add(who)
    result = events(client.post("/chat/stream", json={"question": "When does the bakery open?"}, headers=who))[-1]["result"]
    assert result["answered"] and [s["document_title"] for s in result["sources"]] == ["Plan"]
    assert result["trace"]["collections"] == ["sales"]


def test_other_accounts_and_other_teams_do_not_see_it():
    one, two = visitor("ayesha"), visitor("ayesha")
    add(one)
    assert titles(one) == ["Plan"] and titles(two) == []
    source = client.get("/documents", headers=one).json()[0]["source"]
    assert client.get("/documents/text", params={"source": source}, headers=two).status_code == 404
    assert client.delete("/documents", params={"source": source}, headers=two).status_code == 404
    dev = visitor("bilal", current=one)
    assert titles(dev) == []
    assert titles(visitor("ayesha", current=dev)) == ["Plan"]


@pytest.mark.parametrize("change", [{"collection": "dev"}, {"space": "v-someone-else"}])
def test_a_foreign_chunk_is_refused(monkeypatch, change):
    who = visitor("ayesha")
    add(who)
    chunks, vectors = private_store.load_chunks(user_of(who).space, "sales")
    chunks[0].metadata.update(change)
    live_index.forget(user_of(who).space)
    monkeypatch.setattr(live_index, "load_chunks", lambda space, team: (chunks, vectors))
    with pytest.raises(PermissionError):
        team_documents("sales", space=user_of(who).space)
    with pytest.raises(PermissionError):
        get_retriever("sales", space=user_of(who).space).invoke("bakery")


def test_nothing_is_written_to_the_disk_or_the_shared_index(public_site):
    before = {p for p in (public_site / "uploads").rglob("*")}
    add(visitor("ayesha"), "Mine.docx")
    assert {p for p in (public_site / "uploads").rglob("*")} == before
    settings.demo_login = False  # monkeypatch puts it back
    retriever.refresh_keyword_index()
    assert {d.title for d in team_documents("sales")} == {"Demo"}


def test_replace_and_delete():
    who = visitor("ayesha")
    add(who)
    again = add(who, blocks=(("Heading 2", "Hours"), ("Normal", "Our bakery opens at nine.")))
    assert again.json()["replaced"] is True and titles(who) == ["Plan"]
    source = again.json()["source"]
    text = str(client.get("/documents/text", params={"source": source}, headers=who).json())
    assert "nine" in text and "seven" not in text
    assert client.delete("/documents", params={"source": source}, headers=who).status_code == 204
    assert titles(who) == []
    assert get_retriever("sales", space=user_of(who).space).invoke("bakery") == []


def test_an_old_version_is_left_out_of_answers_but_stays_readable():
    who = visitor("ayesha")
    space = user_of(who).space
    source = add(who, "Old prices.docx", document_date="2024-05-04", old="true").json()["source"]
    add(who, "New prices.docx", document_date="2026-02-01")
    assert [(d["title"], d["date"], d["superseded"]) for d in client.get("/documents", headers=who).json()] == [
        ("New prices", "2026-02-01", False), ("Old prices", "2024-05-04", True)]

    def found() -> set[str]:
        return {d.metadata["document_title"] for d in get_retriever("sales", space=space).invoke("bakery")}
    assert found() == {"New prices"}
    context = chain.format_context(chain.search("bakery", "sales", space=space))
    assert "(document date: 2026-02-01)" in context

    change = {"source": source, "date": "2024-06-01", "old": False}
    assert client.patch("/documents", json=change, headers=visitor("ayesha")).status_code == 404
    assert client.patch("/documents", json=change, headers=who).status_code == 204
    assert found() == {"New prices", "Old prices"}
    assert client.get("/documents/text", params={"source": source}, headers=who).json()["date"] == "2024-06-01"


def test_a_future_date_is_refused():
    who = visitor("ayesha")
    assert add(who, document_date="2999-01-01").status_code == 422
    source = add(who).json()["source"]
    assert client.patch("/documents", json={"source": source, "date": "2999-01-01", "old": False}, headers=who).status_code == 422


def fill(who) -> None:
    """Something of every kind that an account can store."""
    add(who)
    events(client.post("/chat/stream", json={"question": "When do we open?"}, headers=who))
    client.post("/preferences", json={"text": "Use short answers"}, headers=who)
    client.post("/requests", json={"to_team": "dev", "question": "Is the oven ready?"}, headers=who)
    user = user_of(who)
    with get_session() as session:
        session.add(GapRow(space=user.space, team_id="sales", key="x", question="x"))
        session.add(DecisionRow(space=user.space, team_id="sales", key="k", decision="both", decided_by="Visitor"))
        session.commit()
    ConflictCheck("sales", user.space).build()


def stored() -> dict[str, int]:
    """Rows per table, without the daily counters."""
    with get_session() as session:
        return {name: session.scalar(select(func.count()).select_from(table))
                for name, table in Base.metadata.tables.items() if name != "usage"}


@pytest.fixture
def no_conflicts(monkeypatch):
    monkeypatch.setattr(ConflictCheck, "run", lambda self, documents: {"conflicts": [], "documents": len(documents)})


def test_deleting_an_account_removes_everything_of_it_and_nothing_else(no_conflicts):
    before = stored()
    who = visitor("ayesha")
    fill(who)
    one = {name: count - before[name] for name, count in stored().items()}
    assert all(one[name] for name in ("users", "accounts", "conversations", "messages", "preferences", "gaps",
                                      "team_requests", "conflict_decisions", "insights", "document_chunks"))
    other = visitor("bilal")
    other = visitor("ayesha", current=other)
    fill(other)
    assert client.delete("/auth/account", headers=who).status_code == 204
    one["audit_log"] += 1  # the other account also moved once
    assert {name: count - before[name] for name, count in stored().items()} == one  # the other account is complete
    assert client.get("/auth/me", headers=who).status_code == 401
    assert titles(other) == ["Plan"]


def test_deleting_a_document_removes_the_analyses_that_quote_it(no_conflicts):
    who = visitor("ayesha")
    source = add(who).json()["source"]
    check = ConflictCheck("sales", user_of(who).space)
    check.build()
    assert check.saved() == {"conflicts": [], "documents": 1}  # the space is never sent to the website
    client.delete("/documents", params={"source": source}, headers=who)
    assert check.saved() is None


def test_storage_limits(monkeypatch):
    who = visitor("ayesha")
    monkeypatch.setattr(private_store, "MAX_DOCUMENTS", 1)
    assert add(who).status_code == 201
    assert add(who, "Second.docx").status_code == 422
    assert add(who).status_code == 201  # replacing is always possible
    assert add(visitor("bilal", current=who), "Second.docx").status_code == 201  # every team has its own room
    monkeypatch.setattr(private_store, "MAX_TEAM_CHARS", 10)
    assert add(visitor("ayesha")).status_code == 422


def test_uploads_count_and_large_files_are_refused(monkeypatch):
    who = visitor("ayesha")
    big = client.post("/documents/upload", files={"file": ("a.pdf", b"x" * (4 * 1024 * 1024 + 1))}, headers=who)
    assert big.status_code == 413
    monkeypatch.setattr(settings, "limit_person", 1)
    assert [add(who).status_code for _ in range(2)] == [201, 429]


def test_gap_answer_becomes_an_own_document():
    who = visitor("ayesha")
    events(client.post("/chat/stream", json={"question": "Who has the keys?"}, headers=who))
    gap = client.get("/gaps", headers=who).json()[0]
    path = f"/gaps/{gap['id']}/answer"
    body = {"text": "Omar keeps the keys of the bakery."}
    assert client.post(path, json=body, headers=visitor("ayesha")).status_code == 404
    assert client.post(path, json=body, headers=who).json()["status"] == "answered"
    assert len(titles(who)) == 1
    assert add(who).status_code == 201
    note, other = sorted((d["source"] for d in client.get("/documents", headers=who).json()), key=lambda s: "Team note" not in s)
    client.delete("/documents", params={"source": other}, headers=who)
    assert client.get("/gaps", headers=who).json()[0]["status"] == "answered"
    client.delete("/documents", params={"source": note}, headers=who)  # nothing answers it any more
    assert client.get("/gaps", headers=who).json()[0]["status"] == "open"


def test_a_refused_file_costs_nothing(monkeypatch):
    who = visitor("ayesha")
    monkeypatch.setattr(settings, "limit_person", 1)
    broken = client.post("/documents/upload", files={"file": ("a.docx", b"no zip")}, headers=who)
    assert (broken.status_code, add(who).status_code, add(who).status_code) == (422, 201, 429)


def test_a_confidential_passage_does_not_leave_the_own_team(monkeypatch):
    monkeypatch.setattr("app.api.team.find_secrets", lambda *a: [])
    dev = visitor("bilal")
    sales = visitor("ayesha", current=dev)
    add(sales)
    dev = visitor("bilal", current=sales)
    sent = client.post("/requests", json={"to_team": "sales", "question": "What is the rent?"}, headers=dev).json()
    with get_session() as session:  # as if a teammate had asked: nobody answers their own question
        session.get(RequestRow, sent["id"]).asked_by_id = "acc-someone"
        session.commit()
    sales = visitor("ayesha", current=dev)
    path = f"/requests/{sent['id']}/decide"
    leak = {"approve": True, "reply": "The bakery rent is 900 euros a month until June."}
    assert client.post(path, json=leak, headers=sales).status_code == 422
    assert client.post(path, json={"approve": True, "reply": "We open at seven."}, headers=sales).status_code == 200


def test_two_accounts_with_the_same_file_do_not_share_an_analysis():
    keys = set()
    for _ in range(2):
        who = visitor("ayesha")
        add(who)
        keys.add(ConflictCheck("sales", user_of(who).space).key)
    assert len(keys) == 2


def test_prompts_do_not_name_the_demo_company(monkeypatch):
    from datetime import date

    text = chain.PROMPT.format(**chain._prompt_input("q", "sales", [], ""))
    assert "Nimbleleaf" not in text and "for the Sales team." in text
    assert reference_date() == date.today() and load_approved("sales") is None
    monkeypatch.setattr(settings, "demo_login", False)
    assert workplace() == " at Nimbleleaf Software"  # the evaluated prompt stays word for word the same
    assert re.match(r"You are TeamMind, the assistant for the Sales team at Nimbleleaf Software\.\n",
                    chain.PROMPT.format(**chain._prompt_input("q", "sales", [], "")).removeprefix("System: "))

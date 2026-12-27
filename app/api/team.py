"""Everything around a team's knowledge: profile, preferences, gaps, insights and cross-team requests.

Rows are filtered by the team in the JWT and by the user's space, so accounts on the public site never see each other.
"""

import logging
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.api.auth import CurrentUser, address_of
from app.api.chat import paid
from app.core.audit import record
from app.core.auth import User
from app.core.database import LEAD, AccountRow, DecisionRow, GapRow, PreferenceRow, RequestRow, UserRow, get_session
from app.core.limits import spend
from app.ingestion.private_store import NotYours
from app.ingestion.uploads import InvalidDocument, prepare_note, store_upload
from app.profiles.store import load_approved
from app.rag.chain import TEAM_NAMES
from app.rag.insights import PRESETS, CompareTable, ConflictCheck, Insight, ThenAndNow, clean_words
from app.rag.requests import NotAllowedToShare, check_reply, draft_reply, find_secrets, has_secrets
from app.retrieval.retriever import refresh_keyword_index

log = logging.getLogger(__name__)
router = APIRouter(tags=["team"])

INSIGHT_COST = 5  # reads every document of the team, so it counts as five questions
MAX_PREFERENCES = 10
Team = Literal["dev", "sales", "social"]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _teammate(user: User):
    """The people of the team, in the same organization. The demo company's people have no account."""
    accounts = select(AccountRow.user_id)
    own = UserRow.user_id.in_(accounts.where(AccountRow.space == user.space)) if user.is_visitor else UserRow.user_id.not_in(accounts)
    return and_(UserRow.team_id == user.team_id, own)


# ---- profile and personal preferences ----

@router.get("/profile")
def profile(user: CurrentUser) -> dict:
    """The team's approved writing profile, and the teammates a gap can be given to."""
    approved = load_approved(user.team_id)
    with get_session() as session:
        names = session.scalars(select(UserRow.name).where(_teammate(user)).order_by(UserRow.name))
        return {"profile": approved.model_dump() if approved else None, "teammates": list(names)}


class NewPreference(Body):
    text: str = Field(min_length=3, max_length=200)


@router.get("/preferences")
def list_preferences(user: CurrentUser) -> list[dict]:
    with get_session() as session:
        rows = session.scalars(select(PreferenceRow).where(PreferenceRow.owner == user.owner).order_by(PreferenceRow.id))
        return [{"id": r.id, "text": r.text} for r in rows]


@router.post("/preferences", status_code=201)
def add_preference(body: NewPreference, user: CurrentUser) -> list[dict]:
    with get_session() as session:
        known = session.scalars(select(PreferenceRow.text).where(PreferenceRow.owner == user.owner)).all()
        if len(known) >= MAX_PREFERENCES:
            raise HTTPException(409, f"You can save {MAX_PREFERENCES} preferences. Delete one first")
        text = clean_words(body.text)
        if text not in known:
            session.add(PreferenceRow(owner=user.owner, text=text))
            session.commit()
    return list_preferences(user)


@router.delete("/preferences/{preference_id}", status_code=204)
def delete_preference(preference_id: int, user: CurrentUser) -> None:
    with get_session() as session:
        row = session.get(PreferenceRow, preference_id)
        if row is None or row.owner != user.owner:
            raise HTTPException(404, "Preference not found")
        session.delete(row)
        session.commit()


# ---- gaps ----

class GapChange(Body):
    status: Literal["open", "assigned", "dismissed"]
    assignee: str | None = None


def _gap(row: GapRow) -> dict:
    return {"id": row.id, "question": row.question, "times": row.times, "status": row.status, "assignee": row.assignee}


@router.get("/gaps")
def list_gaps(user: CurrentUser) -> list[dict]:
    with get_session() as session:
        rows = session.scalars(select(GapRow).where(GapRow.space == user.space, GapRow.team_id == user.team_id)
                               .order_by(GapRow.times.desc(), GapRow.id.desc()).limit(100))
        return [_gap(r) for r in rows]


@router.post("/gaps/{gap_id}")
def change_gap(gap_id: int, change: GapChange, user: CurrentUser) -> dict:
    with get_session() as session:
        row = session.get(GapRow, gap_id)
        if row is None or row.space != user.space or row.team_id != user.team_id:
            raise HTTPException(404, "Gap not found")
        if change.status == "assigned" and session.scalar(select(UserRow.user_id).where(
                _teammate(user), UserRow.name == (change.assignee or "")).limit(1)) is None:
            raise HTTPException(422, "Choose someone from your own team")
        row.status = change.status
        row.assignee = change.assignee if change.status == "assigned" else None
        row.updated_at = datetime.now(timezone.utc)
        session.commit()
        return _gap(row)


class GapAnswer(Body):
    text: str = Field(min_length=10, max_length=4000)


@router.post("/gaps/{gap_id}/answer")
def answer_gap(gap_id: int, body: GapAnswer, user: CurrentUser, request: Request) -> dict:
    """Write down what the documents were missing. It becomes a document of the team, so the next
    person who asks gets an answer with a source and the writer's name."""
    with get_session() as session:
        row = session.get(GapRow, gap_id)
        if row is None or row.space != user.space or row.team_id != user.team_id:
            raise HTTPException(404, "Gap not found")
        number, question = row.id, row.question
    try:  # no transaction is open while the document is embedded
        note = prepare_note(number, question, body.text, user)
        spend(user, address_of(request))
        store_upload(note, user)
    except InvalidDocument as error:
        raise HTTPException(422, str(error)) from error
    except NotYours as error:
        raise HTTPException(403, "A teammate already answered this. Only they or your team lead can change the answer") from error
    refresh_keyword_index()
    with get_session() as session:
        row = session.get(GapRow, gap_id)
        if row is None:
            raise HTTPException(404, "Gap not found")
        row.status, row.assignee, row.updated_at = "answered", user.name, datetime.now(timezone.utc)
        session.commit()
        return _gap(row)


# ---- insights: compare, then and now, conflicts ----

Short = Annotated[str, StringConstraints(min_length=2, max_length=60)]


class CompareRequest(Body):
    subject: Short
    questions: list[Short] = Field(min_length=1, max_length=5)


def _run(insight: Insight, user: User, request: Request) -> dict:
    """The saved result if the documents have not changed; otherwise one paid call."""
    if not insight.documents:
        raise HTTPException(422, "Add a document first")
    saved = insight.saved()
    if saved is None:
        spend(user, request.client.host if request.client else "unknown", INSIGHT_COST)
        saved = insight.build()
    return saved


@router.get("/insights/compare")
def saved_comparison(user: CurrentUser) -> dict:
    """The team's usual comparison, with its result when it is already there. Free."""
    subject, questions = PRESETS[user.team_id]
    return {"subject": subject, "questions": questions,
            "result": CompareTable(user.team_id, user.space, subject=subject, questions=questions).saved()}


@router.post("/insights/compare")
def compare(body: CompareRequest, user: CurrentUser, request: Request) -> dict:
    questions = list(dict.fromkeys(clean_words(q) for q in body.questions))
    return _run(CompareTable(user.team_id, user.space, subject=clean_words(body.subject), questions=questions), user, request)


@router.get("/insights/timeline")
def saved_timeline(user: CurrentUser) -> dict:
    return {"result": ThenAndNow(user.team_id, user.space).saved()}


@router.post("/insights/timeline")
def timeline(user: CurrentUser, request: Request) -> dict:
    return _run(ThenAndNow(user.team_id, user.space), user, request)


def _with_decisions(result: dict | None, user: User) -> dict | None:
    if result is None:
        return None
    with get_session() as session:
        rows = session.scalars(select(DecisionRow).where(DecisionRow.space == user.space,
                                                         DecisionRow.team_id == user.team_id))
        made = {r.key: {"decision": r.decision, "by": r.decided_by} for r in rows}
    return {**result, "conflicts": [{**c, "decided": made.get(c["key"])} for c in result["conflicts"]]}


@router.get("/insights/conflicts")
def saved_conflicts(user: CurrentUser) -> dict:
    return {"result": _with_decisions(ConflictCheck(user.team_id, user.space).saved(), user)}


@router.post("/insights/conflicts")
def check_conflicts(user: CurrentUser, request: Request) -> dict:
    return _with_decisions(_run(ConflictCheck(user.team_id, user.space), user, request), user)


class Decision(Body):
    key: str = Field(pattern=r"^[0-9a-f]{64}$")
    decision: Literal["first", "second", "both"]


@router.post("/insights/conflicts/decide")
def decide_conflict(body: Decision, user: CurrentUser) -> dict:
    """Record who decided what. Documents and answers are not changed by this."""
    result = ConflictCheck(user.team_id, user.space).saved()
    if result is None or body.key not in {c["key"] for c in result["conflicts"]}:
        raise HTTPException(404, "Conflict not found")
    with get_session() as session:
        row = session.scalar(select(DecisionRow).where(DecisionRow.space == user.space,
                                                       DecisionRow.team_id == user.team_id, DecisionRow.key == body.key))
        if row is None:
            row = DecisionRow(space=user.space, team_id=user.team_id, key=body.key)
            session.add(row)
        row.decision, row.decided_by = body.decision, user.name
        conflict = next(c for c in result["conflicts"] if c["key"] == body.key)
        chosen = "both are right" if body.decision == "both" else f"{conflict[body.decision]['value']} is right"
        record(session, user, f"decided about {conflict['topic']}: {chosen}", team=True)
        session.commit()
    return _with_decisions(result, user)


# ---- through the glass: requests between teams ----

class NewRequest(Body):
    to_team: Team
    question: str = Field(min_length=5, max_length=500)


class RequestDecision(Body):
    approve: bool
    reply: str = Field(default="", max_length=2000)
    # The lead saw the warning about a possible secret and sends the reply anyway. This is recorded.
    despite_warning: bool = False


def _may_delete(row: RequestRow, user: User) -> bool:
    """The person who asked and their team lead at any time; the lead of the asked team once it is decided."""
    if row.from_team == user.team_id:
        return user.role == LEAD or row.asked_by_id == user.user_id
    return user.role == LEAD and row.status != "waiting"


def _view(row: RequestRow, user: User) -> dict:
    """The asking team gets the approved reply only: never the draft, its sources, or whether one exists."""
    shown = {"id": row.id, "from_team": row.from_team, "to_team": row.to_team, "asked_by": row.asked_by,
             "question": row.question, "status": row.status, "decided_by": row.decided_by,
             "reply": row.reply if row.status == "approved" else None, "deletable": _may_delete(row, user)}
    return {**shown, "draft": row.draft} if user.team_id == row.to_team else shown


def _add_draft(request_id: int, question: str, to_team: str, space: str) -> None:
    """Runs after the response, so the asking team does not wait and learns nothing from the delay."""
    draft = {"text": "", "sources": []}
    try:
        draft = draft_reply(question, to_team, space) or draft
    finally:
        with get_session() as session:
            row = session.get(RequestRow, request_id)
            if row is not None:
                row.draft = draft
                session.commit()


@router.get("/requests")
def list_requests(user: CurrentUser) -> list[dict]:
    with get_session() as session:
        rows = session.scalars(select(RequestRow).where(
            RequestRow.space == user.space,
            (RequestRow.to_team == user.team_id) | (RequestRow.from_team == user.team_id))
            .order_by(RequestRow.id.desc()).limit(100))
        return [_view(r, user) for r in rows]


@router.post("/requests", status_code=201)
def ask_team(body: NewRequest, user: CurrentUser, tasks: BackgroundTasks, request: Request) -> dict:
    if body.to_team == user.team_id:
        raise HTTPException(422, "Choose another team")
    try:  # a question leaves the team too
        check_reply(body.question, user.team_id, user.space)
    except NotAllowedToShare as error:
        raise HTTPException(422, str(error)) from error
    spend(user, address_of(request))
    with get_session() as session:
        row = RequestRow(space=user.space, from_team=user.team_id, to_team=body.to_team,
                         asked_by=user.name, asked_by_id=user.user_id, question=body.question)
        session.add(row)
        record(session, user, f"asked {TEAM_NAMES[body.to_team]}: {body.question}", team=True)
        session.commit()
        tasks.add_task(_add_draft, row.id, body.question, body.to_team, user.space)
        return _view(row, user)


def _waiting(session: Session, request_id: int, user: User, lock: bool = False) -> RequestRow:
    """A request that waits for the lead of the asked team. Everyone else is refused."""
    row = session.scalar(select(RequestRow).where(RequestRow.id == request_id).with_for_update() if lock
                         else select(RequestRow).where(RequestRow.id == request_id))
    if row is None or row.space != user.space or row.to_team != user.team_id:
        raise HTTPException(404, "Request not found")
    if user.role != LEAD:
        raise HTTPException(403, "Only your team lead can answer another team")
    if row.asked_by_id == user.user_id:  # someone who asked, and was then moved to the asked team
        raise HTTPException(403, "You asked this question yourself, so someone else must answer it")
    if row.status != "waiting":
        raise HTTPException(409, "This request already has a decision")
    return row


@router.post("/requests/{request_id}/decide")
def decide_request(request_id: int, body: RequestDecision, user: CurrentUser, request: Request) -> dict:
    """The lead of the asked team decides, once. The reply is exactly the text that the lead approved.

    If it seems to give away a secret in other words, nothing is sent yet: the answer holds `warning`, the
    confidential passages, and the lead has to confirm with `despite_warning`.
    """
    if body.approve and not body.reply:
        raise HTTPException(422, "Write the reply first")
    with get_session() as session:
        question = _waiting(session, request_id, user).question
    secrets: list[str] = []
    if body.approve:
        try:
            check_reply(body.reply, user.team_id, user.space)
        except NotAllowedToShare as error:
            raise HTTPException(422, str(error)) from error
        if has_secrets(user.team_id, user.space):
            spend(user, address_of(request))
            try:
                secrets = find_secrets(question, body.reply, user.team_id, user.space)
            except Exception as error:  # an unchecked reply never leaves
                log.exception("Checking a reply failed")
                raise HTTPException(503, "The reply could not be checked for secrets, so it was not sent. Please try again") from error
    with get_session() as session:
        row = _waiting(session, request_id, user, lock=True)
        if secrets and not body.despite_warning:
            return {**_view(row, user), "warning": secrets}
        row.status = "approved" if body.approve else "declined"
        row.reply = body.reply if body.approve else None
        row.decided_by = user.name
        other = TEAM_NAMES[row.from_team]
        record(session, user, f"answered {other}: {row.reply}" if body.approve else f"declined the question of {other}: {question}", team=True)
        if secrets:
            record(session, user, f"sent this answer to {other} although TeamMind warned that it may give away a secret", team=True)
        record(session, user, f"answered your question: {row.reply}" if body.approve else f"declined your question: {question}", team=row.from_team)
        session.commit()
        return _view(row, user)


@router.delete("/requests/{request_id}", status_code=204)
def delete_request(request_id: int, user: CurrentUser) -> None:
    """Take a question back, or clear an old one. It disappears for both teams; the change history keeps its line."""
    with get_session() as session:
        row = session.scalar(select(RequestRow).where(RequestRow.id == request_id).with_for_update())
        if row is None or row.space != user.space or user.team_id not in (row.from_team, row.to_team):
            raise HTTPException(404, "Request not found")
        if not _may_delete(row, user):
            raise HTTPException(403, "Only the person who asked or a team lead can delete this")
        record(session, user, f"deleted a question from {TEAM_NAMES[row.from_team]} to {TEAM_NAMES[row.to_team]}", team=True)
        session.delete(row)
        session.commit()

"""Questions and saved chats, always scoped to the user and team in the JWT.

POST /chat answers one question and saves nothing. POST /chat/stream is what the website uses:
live typing, follow-up questions and saved chats.
"""

import json
import logging
import re
from collections.abc import Iterator
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api.auth import CurrentUser
from app.core.auth import User
from app.core.database import ConversationRow, GapRow, MessageRow, PreferenceRow, get_session
from app.core.limits import spend
from app.rag import chain
from app.rag.chain import RagAnswer, answer_question, stream_answer
from app.rag.export import answer_to_docx
from app.rag.followup import HISTORY_TURNS, Turn, next_questions
from app.rag.voice import AUDIO_TYPES, MAX_AUDIO_BYTES, transcribe
from app.retrieval.retriever import team_documents

log = logging.getLogger(__name__)
router = APIRouter(tags=["chat"])


def paid(cost: int = 1):
    """Dependency: count a paid action against today's limits before it runs."""
    def check(request: Request, user: CurrentUser) -> None:
        spend(user, request.client.host if request.client else "unknown", cost)
    return Depends(check)


class ChatRequest(BaseModel):
    # extra="forbid": a client that sends its own team_id gets a 422, not silent trust.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: str = Field(min_length=1, max_length=2000)


class StreamRequest(ChatRequest):
    chat_id: int | None = None  # None starts a new chat


class Feedback(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    rating: Literal["up", "down"] | None  # None takes the rating back
    note: str = Field(default="", max_length=500)


class ChatSummary(BaseModel):
    id: int
    title: str
    updated_at: datetime


class SavedMessage(BaseModel):
    id: int
    question: str
    result: RagAnswer
    rating: str | None


class SavedChat(ChatSummary):
    messages: list[SavedMessage]


def own_chat(session: Session, chat_id: int, user: User) -> ConversationRow:
    """The chat, only if it belongs to this person and team. Otherwise the same 404 as for a missing one."""
    chat = session.get(ConversationRow, chat_id)
    if chat is None or chat.owner != user.owner or chat.team_id != user.team_id:
        raise HTTPException(404, "Chat not found")
    return chat


def own_message(session: Session, message_id: int, user: User) -> MessageRow:
    message = session.get(MessageRow, message_id)
    if message is None:
        raise HTTPException(404, "Message not found")
    own_chat(session, message.conversation_id, user)
    return message


def question_key(question: str) -> str:
    return " ".join(re.findall(r"\w+", question.lower()))[:200]


def _update_gap(session: Session, user: User, question: str, answered: bool) -> None:
    """An unanswered question opens a gap (or counts again); a later answer closes it."""
    key = question_key(question)
    if not key:
        return
    gap = session.scalar(select(GapRow).where(GapRow.space == user.space, GapRow.team_id == user.team_id,
                                              GapRow.key == key).with_for_update())
    if gap is None:
        if not answered:
            session.add(GapRow(space=user.space, team_id=user.team_id, key=key, question=question))
        return
    if answered:
        gap.status = "answered"
    else:
        gap.times += 1
        if gap.status == "answered":
            gap.status = "open"
    gap.updated_at = datetime.now(timezone.utc)


def _save(user: User, chat_id: int | None, question: str, result: RagAnswer) -> tuple[int, int]:
    """Store the finished answer. Returns (chat id, message id)."""
    with get_session() as session:
        if chat_id is None:
            chat = ConversationRow(owner=user.owner, team_id=user.team_id, title=question[:80])
            session.add(chat)
            session.flush()
        else:
            chat = own_chat(session, chat_id, user)
        message = MessageRow(conversation_id=chat.id, question=question, result=result.model_dump())
        session.add(message)
        chat.updated_at = datetime.now(timezone.utc)
        session.commit()
        ids = chat.id, message.id
    try:  # the gap list is a by-product; it must never cost someone their answer
        with get_session() as session:
            _update_gap(session, user, result.trace.query if result.trace else question, result.answered)
            session.commit()
    except Exception:
        log.exception("Could not update the gap list")
    return ids


@router.post("/chat", response_model=RagAnswer, dependencies=[paid()])
def chat(request: ChatRequest, user: CurrentUser) -> RagAnswer:
    # The team is taken from the verified token, never from the request.
    return answer_question(request.question, team_id=user.team_id, space=user.space)


@router.post("/chat/stream", dependencies=[paid()])
def chat_stream(request: StreamRequest, user: CurrentUser) -> StreamingResponse:
    """One JSON object per line: steps, pieces of text, then the full answer (see stream_answer)."""
    history: list[Turn] = []
    with get_session() as session:
        if request.chat_id is not None:
            own_chat(session, request.chat_id, user)
            rows = session.scalars(select(MessageRow).where(MessageRow.conversation_id == request.chat_id)
                                   .order_by(MessageRow.id.desc()).limit(HISTORY_TURNS)).all()
            history = [Turn(question=r.question, answer=r.result["answer"]) for r in reversed(rows)]
        preferences = list(session.scalars(select(PreferenceRow.text).where(PreferenceRow.owner == user.owner)
                                           .order_by(PreferenceRow.id)))

    def lines() -> Iterator[str]:
        try:
            for event in stream_answer(request.question, user.team_id, history, preferences, user.space):
                if event["type"] == "done":
                    result = event["result"]
                    chat_id, message_id = _save(user, request.chat_id, request.question, result)
                    event = {"type": "done", "chat_id": chat_id, "message_id": message_id,
                             "result": result.model_dump()}
                yield json.dumps(event, ensure_ascii=False) + "\n"
        except Exception:  # the response has started, so the error travels inside the stream
            log.exception("Answering failed")
            yield json.dumps({"type": "error", "message": "The answer could not be finished. Please try again."}) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.get("/chats", response_model=list[ChatSummary])
def list_chats(user: CurrentUser) -> list[ChatSummary]:
    with get_session() as session:
        rows = session.scalars(select(ConversationRow).where(
            ConversationRow.owner == user.owner, ConversationRow.team_id == user.team_id)
            .order_by(ConversationRow.updated_at.desc(), ConversationRow.id.desc()).limit(50))
        return [ChatSummary(id=r.id, title=r.title, updated_at=r.updated_at) for r in rows]


@router.get("/chats/{chat_id}", response_model=SavedChat)
def read_chat(chat_id: int, user: CurrentUser) -> SavedChat:
    with get_session() as session:
        chat = own_chat(session, chat_id, user)
        rows = session.scalars(select(MessageRow).where(MessageRow.conversation_id == chat_id).order_by(MessageRow.id))
        return SavedChat(id=chat.id, title=chat.title, updated_at=chat.updated_at, messages=[
            SavedMessage(id=r.id, question=r.question, result=RagAnswer.model_validate(r.result), rating=r.rating)
            for r in rows])


@router.delete("/chats/{chat_id}", status_code=204)
def delete_chat(chat_id: int, user: CurrentUser) -> None:
    with get_session() as session:
        chat = own_chat(session, chat_id, user)
        session.execute(delete(MessageRow).where(MessageRow.conversation_id == chat_id))
        session.delete(chat)
        session.commit()


@router.post("/messages/{message_id}/feedback", status_code=204)
def give_feedback(message_id: int, feedback: Feedback, user: CurrentUser) -> None:
    with get_session() as session:
        message = own_message(session, message_id, user)
        message.rating, message.note = feedback.rating, feedback.note or None
        session.commit()


@router.post("/messages/{message_id}/next")
def suggest_next(message_id: int, user: CurrentUser) -> list[str]:
    """Questions to ask next, from the documents this answer used. Tried once per answer, so it needs
    no limit of its own: every answer was already counted."""
    with get_session() as session:
        own_message(session, message_id, user)
        # The lock and the mark come before the AI call, so repeated or simultaneous requests cost nothing.
        message = session.get(MessageRow, message_id, with_for_update=True, populate_existing=True)
        if message is None:  # deleted a moment ago
            raise HTTPException(404, "Message not found")
        result = message.result
        if not result["answered"] or result.get("next_tried") or result.get("next_questions"):
            return result.get("next_questions", [])
        message.result = {**result, "next_tried": True}
        session.commit()
    used = {s["source"] for s in result["sources"] if s["cited"]}
    documents = [f"{d.title}\n{d.text}" for d in team_documents(user.team_id, space=user.space) if d.source in used]
    if not documents:
        return []
    try:
        found = next_questions(result["question"], result["answer"], documents, chain.answer_llm())
    except Exception:  # a suggestion is an extra; the answer is already on the screen
        log.exception("Suggesting questions failed")
        return []
    with get_session() as session:
        message = own_message(session, message_id, user)
        message.result = {**message.result, "next_questions": found}
        session.commit()
    return found


@router.get("/messages/{message_id}/docx")
def download_answer(message_id: int, user: CurrentUser) -> Response:
    """The answer as a Word document."""
    with get_session() as session:
        message = own_message(session, message_id, user)
        content = answer_to_docx(message.question[:120], message.result["answer"], message.result["sources"])
    return Response(content, headers={"Content-Disposition": f'attachment; filename="teammind-{message_id}.docx"'},
                    media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


@router.post("/voice/transcribe", dependencies=[paid()])
def voice(file: UploadFile, user: CurrentUser) -> dict[str, str]:
    """A spoken question as text. The person checks it and sends it as a normal question."""
    extension = AUDIO_TYPES.get((file.content_type or "").split(";")[0].strip().lower())
    if extension is None:
        raise HTTPException(415, "This audio format is not supported")
    audio = file.file.read(MAX_AUDIO_BYTES + 1)
    if len(audio) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "The recording is too long. Keep it under two minutes")
    if not audio:
        raise HTTPException(422, "The recording is empty")
    try:
        text = transcribe(audio, extension, user.team_id, user.space)
    except Exception as error:
        log.exception("Transcription failed")
        raise HTTPException(502, "The recording could not be understood. Please try again") from error
    if not text:
        raise HTTPException(422, "No speech was heard. Please try again")
    return {"text": text}

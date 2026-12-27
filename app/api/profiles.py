"""The team profile of an organization on the public site. Everyone in the team reads it; only its lead changes it."""

from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from app.api.auth import CurrentUser, address_of
from app.api.team import INSIGHT_COST
from app.core.auth import User
from app.core.database import LEAD
from app.core.limits import spend
from app.profiles import live
from app.profiles.live import LiveProfile, ProfileProblem

router = APIRouter(prefix="/team-profile", tags=["profile"])


def member(user: CurrentUser) -> User:
    if not user.is_visitor:  # the demo company's profiles are approved on the developer's PC (app/profiles/approve.py)
        raise HTTPException(404, "Not found")
    return user


def lead(user: Annotated[User, Depends(member)]) -> User:
    if user.role != LEAD:
        raise HTTPException(403, "Only the team lead can change the team profile")
    return user


Member = Annotated[User, Depends(member)]
Lead = Annotated[User, Depends(lead)]


@contextmanager
def rules():
    try:
        yield
    except ProfileProblem as problem:
        raise HTTPException(409, str(problem)) from problem


@router.get("")
def show(user: Member) -> dict:
    return live.overview(user)


@router.post("/draft")
def build(user: Lead, request: Request) -> dict:
    """Let the AI write a draft from the team's open documents. `removed` counts points without a real quote."""
    documents = live.open_texts(user)
    if not documents:
        raise HTTPException(422, "Add a document that is not confidential first")
    spend(user, address_of(request), INSIGHT_COST)
    with rules():
        removed = live.build_draft(user, documents)
    return {**live.overview(user), "removed": removed}


@router.put("/draft")
def save(content: LiveProfile, user: Lead) -> dict:
    with rules():
        live.finish_draft(user, content, approve=False)
    return live.overview(user)


@router.post("/approve")
def approve(content: LiveProfile, user: Lead) -> dict:
    with rules():
        live.finish_draft(user, content, approve=True)
    return live.overview(user)


@router.delete("/draft")
def discard(user: Lead) -> dict:
    live.discard_draft(user)
    return live.overview(user)


@router.post("/versions/{version}/draft")
def start_from(version: int, user: Lead) -> dict:
    with rules():
        live.draft_from(user, version)
    return live.overview(user)

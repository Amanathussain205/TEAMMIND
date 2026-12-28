"""The People page of the public site: who is in the organization, and in which team.

    GET    /people                    everyone; open invitations only for an admin
    GET    /people/history            who changed what: people for everyone, a team's work for that team
    PATCH  /people/organization       a new name for the organization        (admin)
    POST   /people/invitations        invite an email address to a team, and email the person  (admin)
    GET    /people/invited            invitations you cannot use, because your email already has this account
    DELETE /people/invitations/{id}   cancel an invitation                   (admin)
    PATCH  /people/{user_id}          change someone's team and role         (admin)
    DELETE /people/{user_id}          remove someone                         (admin)
    DELETE /auth/account              leave and delete your own account
    DELETE /auth/organization         delete the organization with everyone  (admin)

Hiding a button protects nothing, so the rules are checked in app/core/people.py.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request

from app.api.accounts import Body, Email, Name, Team, demo_only
from app.api.auth import CurrentUser, TokenResponse, address_of
from app.core import audit, people
from app.core.auth import create_access_token
from app.retrieval.live_index import forget

router = APIRouter(tags=["people"], dependencies=[Depends(demo_only)])
Role = Literal["member", "lead"]


class NewName(Body):
    name: Name


class Invitation(Body):
    email: Email
    team_id: Team
    role: Role


class Place(Body):
    team_id: Team
    role: Role
    is_admin: bool


@contextmanager
def rules() -> Iterator[None]:
    try:
        yield
    except people.NotAdmin as error:
        raise HTTPException(403, "Only an admin can do this") from error
    except people.NotFound as error:
        raise HTTPException(404, "Not found") from error
    except people.PeopleError as error:
        raise HTTPException(409, str(error)) from error


@router.get("/people")
def everyone(user: CurrentUser) -> dict:
    return people.overview(user)


@router.get("/people/history")
def history(user: CurrentUser, before: int | None = None) -> list[dict]:
    return audit.history(user, before)


@router.patch("/people/organization", status_code=204)
def rename(body: NewName, user: CurrentUser) -> None:
    with rules():
        people.rename(user, body.name)


@router.post("/people/invitations", status_code=201)
def invite(body: Invitation, user: CurrentUser, request: Request) -> dict:
    with rules():
        emailed = people.invite(user, body.email, body.team_id, body.role, address_of(request))
    return {**people.overview(user), "emailed": emailed}


@router.get("/people/invited")
def invited(user: CurrentUser) -> list[dict]:
    return people.unusable_invitations(user)


@router.delete("/people/invitations/{invitation_id}", status_code=204)
def cancel(invitation_id: str, user: CurrentUser) -> None:
    with rules():
        people.cancel_invitation(user, invitation_id)


@router.patch("/people/{user_id}")
def change(user_id: str, body: Place, user: CurrentUser) -> TokenResponse | None:
    """An admin who moves themselves gets a new login: the old one names the old team."""
    with rules():
        changed = people.change_person(user, user_id, body.team_id, body.role, body.is_admin)
    return TokenResponse(access_token=create_access_token(changed), user=changed) if user_id == user.user_id else None


@router.delete("/people/{user_id}", status_code=204)
def remove(user_id: str, user: CurrentUser) -> None:
    if user_id == user.user_id:
        raise HTTPException(409, "To leave, delete your own account under Team profile")
    with rules():
        people.remove_person(user, user_id)


@router.delete("/auth/account", status_code=204)
def delete_account(user: CurrentUser) -> None:
    """There is no way back, so the website asks first. The login stops working at once."""
    with rules():
        people.delete_account(user)
    forget(user.space)  # this may have been the last person


@router.delete("/auth/organization", status_code=204)
def delete_organization(user: CurrentUser) -> None:
    with rules():
        people.delete_organization(user)
    forget(user.space)

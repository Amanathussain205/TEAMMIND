"""Accounts on the public site: prove your email, then log in, or join or create an organization.

    POST /auth/email            an email address -> a code is emailed
    POST /auth/email/verify     the code -> log in, or the email is proven
    GET  /auth/google/start     off to Google; it returns to /auth/google/callback
    POST /auth/google           after Google: log in, or the email is proven
    POST /auth/join             use an invitation -> the account and a login token
    POST /auth/organization     create an organization -> the same

Between proving and joining, a signed cookie says who the person is. Everything here answers 404 unless
DEMO_LOGIN=true (see app/core/accounts.py for the reason).
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.api.auth import TokenResponse, address_of
from app.core import google
from app.core.accounts import (AccountError, NewPerson, check_code, create_organization, google_user, invitations_for,
                               join_organization, send_code)
from app.core.auth import User, create_access_token
from app.core.config import settings
from app.core.mail import MailError, mail_connected, mail_ready

STATE, IDENTITY, PERSON = "tm_google_state", "tm_google_person", "tm_new_person"
Team = Literal["dev", "sales", "social"]
Email = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=254,
                                         pattern=r"^[A-Za-z0-9._%+'-]{1,64}@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}$")]

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=60, pattern=r"^[^\x00-\x1f<>]+$")]


def demo_only() -> None:
    if not settings.demo_login:
        raise HTTPException(404, "Not found")


def google_only() -> None:
    if not google.google_ready():
        raise HTTPException(404, "Not found")


router = APIRouter(prefix="/auth", tags=["accounts"], dependencies=[Depends(demo_only)])


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EmailLogin(Body):
    email: Email


class Verify(Body):
    login_id: str = Field(max_length=64)
    code: str = Field(pattern=r"^[0-9]{6}$")


class NewOrganization(Body):
    name: Name
    team_id: Team
    person: Name | None = None  # their own name, if the login did not tell it


class Join(Body):
    invitation_id: str = Field(max_length=64)
    person: Name | None = None


@router.post("/email", status_code=202)
def email_login(body: EmailLogin, request: Request) -> dict:
    if not mail_ready():
        raise HTTPException(404, "Not found")
    try:
        login_id = send_code(body.email, address_of(request))
    except MailError as error:
        raise HTTPException(503, str(error)) from error
    return {"login_id": login_id, "sent": mail_connected()}  # not sent: the code is in the terminal


def _keep(response: Response, name: str, value: str) -> None:
    """A cookie that scripts cannot read and that is sent only to /auth."""
    response.set_cookie(name, value, max_age=google.COOKIE_MINUTES * 60, path="/auth", httponly=True, samesite="lax",
                        secure=settings.site_url.startswith("https://"))


def _welcome(response: Response, person: NewPerson) -> dict:
    """Remember who this is for a few minutes, and say what they can do next."""
    _keep(response, PERSON, google.seal("new-person", {"person": person.model_dump()}))
    return {"name": person.name, "email": person.email, "can_be_invited": person.owns_email, "invitations": invitations_for(person)}


def _proven(cookie: str | None, name: str | None) -> NewPerson:
    try:
        person = NewPerson(**google.unseal("new-person", cookie)["person"])
        return person if person.name else person.model_copy(update={"name": name or ""})
    except google.GoogleError as error:
        raise HTTPException(400, "That took too long. Please log in again.") from error


def _enter(response: Response, user: User) -> TokenResponse:
    response.delete_cookie(PERSON, path="/auth")
    return TokenResponse(access_token=create_access_token(user), user=user)


def _enter_or_welcome(response: Response, found: User | NewPerson) -> dict:
    """The login, or `welcome` for someone who has no account yet."""
    return _enter(response, found).model_dump() if isinstance(found, User) else {"welcome": _welcome(response, found)}


@router.post("/email/verify")
def verify(body: Verify, response: Response) -> dict:
    try:
        return _enter_or_welcome(response, check_code(body.login_id, body.code))
    except AccountError as error:
        raise HTTPException(400, str(error)) from error


@router.get("/google/start", dependencies=[Depends(google_only)])
def google_start() -> RedirectResponse:
    url, cookie = google.start()
    response = RedirectResponse(url, 303)
    _keep(response, STATE, cookie)
    return response


@router.get("/google/callback", dependencies=[Depends(google_only)])
def google_callback(code: str | None = None, state: str | None = None,
                    cookie: Annotated[str | None, Cookie(alias=STATE)] = None) -> RedirectResponse:
    """Google sends the browser here. The website finishes the login with POST /auth/google."""
    try:
        person = google.finish(code, state, cookie)
        response = RedirectResponse("/#google", 303)
        _keep(response, IDENTITY, google.seal("google-person", {"person": person.model_dump()}))
    except google.GoogleError:
        response = RedirectResponse("/#google-failed", 303)
    response.delete_cookie(STATE, path="/auth")
    return response


@router.post("/google", dependencies=[Depends(google_only)])
def google_login(response: Response, cookie: Annotated[str | None, Cookie(alias=IDENTITY)] = None) -> dict:
    try:
        found = google_user(google.GoogleIdentity(**google.unseal("google-person", cookie)["person"]))
    except (google.GoogleError, AccountError) as error:
        raise HTTPException(400, str(error)) from error
    response.delete_cookie(IDENTITY, path="/auth")
    return _enter_or_welcome(response, found)


@router.post("/organization", response_model=TokenResponse)
def create(body: NewOrganization, request: Request, response: Response,
           cookie: Annotated[str | None, Cookie(alias=PERSON)] = None) -> TokenResponse:
    try:
        return _enter(response, create_organization(_proven(cookie, body.person), body.name, body.team_id, address_of(request)))
    except AccountError as error:
        raise HTTPException(400, str(error)) from error


@router.post("/join", response_model=TokenResponse)
def join(body: Join, request: Request, response: Response,
         cookie: Annotated[str | None, Cookie(alias=PERSON)] = None) -> TokenResponse:
    try:
        return _enter(response, join_organization(_proven(cookie, body.person), body.invitation_id, address_of(request)))
    except AccountError as error:
        raise HTTPException(400, str(error)) from error

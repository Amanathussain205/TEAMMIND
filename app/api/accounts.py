"""Accounts on the public site: email with a code, or Continue with Google.

    POST /auth/signup           name, email, password, team -> a code is emailed
    POST /auth/signup/verify    the code -> the account and a login token
    GET  /auth/google/start     off to Google; it returns to /auth/google/callback
    POST /auth/google           after Google: log in, or say that a team is needed first
    POST /auth/team             move to another team, in the same private space
    DELETE /auth/account        delete the account and everything in its space

Everything here answers 404 unless DEMO_LOGIN=true (see app/core/accounts.py for the reason).
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.api.auth import CurrentUser, TokenResponse, address_of
from app.core import google
from app.core.accounts import AccountError, change_team, delete_account, finish_signup, google_user, start_signup
from app.core.auth import create_access_token
from app.core.config import settings
from app.core.mail import MailError, mail_connected, mail_ready

STATE, PERSON = "tm_google_state", "tm_google_person"
Team = Literal["dev", "sales", "social"]
Email = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=254,
                                         pattern=r"^[A-Za-z0-9._%+'-]{1,64}@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}$")]


def demo_only() -> None:
    if not settings.demo_login:
        raise HTTPException(404, "Not found")


def google_only() -> None:
    if not google.google_ready():
        raise HTTPException(404, "Not found")


router = APIRouter(prefix="/auth", tags=["accounts"], dependencies=[Depends(demo_only)])


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SignUp(Body):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=60, pattern=r"^[^\x00-\x1f<>]+$")]
    email: Email
    password: str = Field(min_length=10, max_length=128)
    team_id: Team


class Verify(Body):
    signup_id: str = Field(max_length=64)
    code: str = Field(pattern=r"^[0-9]{6}$")


class NewTeam(Body):
    team_id: Team


class GoogleTeam(Body):
    team_id: Team | None = None


@router.post("/signup", status_code=202)
def signup(body: SignUp, request: Request) -> dict:
    if not mail_ready():
        raise HTTPException(404, "Not found")
    try:
        signup_id = start_signup(body.name, body.email, body.password, body.team_id, address_of(request))
    except MailError as error:
        raise HTTPException(503, str(error)) from error
    return {"signup_id": signup_id, "sent": mail_connected()}  # not sent: the code is in the terminal


@router.post("/signup/verify", response_model=TokenResponse)
def verify(body: Verify) -> TokenResponse:
    try:
        user = finish_signup(body.signup_id, body.code)
    except AccountError as error:
        raise HTTPException(400, str(error)) from error
    return TokenResponse(access_token=create_access_token(user), user=user)


def _keep(response: Response, name: str, value: str) -> None:
    """A cookie that scripts cannot read and that is sent only to /auth."""
    response.set_cookie(name, value, max_age=google.COOKIE_MINUTES * 60, path="/auth", httponly=True, samesite="lax",
                        secure=settings.site_url.startswith("https://"))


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
        _keep(response, PERSON, google.seal("google-person", {"person": person.model_dump()}))
    except google.GoogleError:
        response = RedirectResponse("/#google-failed", 303)
    response.delete_cookie(STATE, path="/auth")
    return response


@router.post("/google", dependencies=[Depends(google_only)])
def google_login(body: GoogleTeam, request: Request, response: Response,
                 cookie: Annotated[str | None, Cookie(alias=PERSON)] = None) -> dict:
    try:
        person = google.GoogleIdentity(**google.unseal("google-person", cookie)["person"])
        user = google_user(person, body.team_id, address_of(request))
    except (google.GoogleError, AccountError) as error:
        raise HTTPException(400, str(error)) from error
    if user is None:
        return {"choose_team": True, "name": person.name}
    response.delete_cookie(PERSON, path="/auth")
    return TokenResponse(access_token=create_access_token(user), user=user).model_dump()


@router.post("/team", response_model=TokenResponse)
def move(body: NewTeam, user: CurrentUser) -> TokenResponse:
    """The old token stops working, because its team no longer matches the database."""
    moved = change_team(user, body.team_id)
    return TokenResponse(access_token=create_access_token(moved), user=moved)


@router.delete("/account", status_code=204)
def remove_account(user: CurrentUser) -> None:
    """There is no way back, so the website asks first. The login stops working at once."""
    delete_account(user)

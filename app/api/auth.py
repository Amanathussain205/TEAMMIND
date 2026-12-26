"""POST /auth/login -> JWT with user_id and team_id. GET /auth/me -> the current user.

The public demo (DEMO_LOGIN=true) uses POST /auth/demo instead: no password, a private space per visitor.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel, ConfigDict

from app.core.auth import (
    InvalidToken,
    User,
    authenticate,
    create_access_token,
    find_user,
    new_space,
    user_from_token,
)
from app.core.config import settings
from app.core.seed import DEMO_USERS

router = APIRouter(prefix="/auth", tags=["auth"])

# Lets the "Authorize" button in /docs log in with a username and password.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")

UNAUTHORIZED = {"WWW-Authenticate": "Bearer"}


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: User


@router.post("/login", response_model=TokenResponse)
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()]) -> TokenResponse:
    if settings.demo_login:
        # The demo password is public (.env.example), and a normal login has no daily limit.
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Password login is off in the public demo")
    user = authenticate(form.username, form.password)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect username or password", headers=UNAUTHORIZED)
    return TokenResponse(access_token=create_access_token(user), user=user)


class DemoLogin(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str


@router.get("/demo")
def demo_people() -> dict:
    """What the sign-in page shows: the demo people, or none when passwords are used."""
    return {"demo": settings.demo_login,
            "people": [u.model_dump() for u in DEMO_USERS] if settings.demo_login else []}


@router.post("/demo", response_model=TokenResponse)
def demo_login(body: DemoLogin, authorization: Annotated[str | None, Header()] = None) -> TokenResponse:
    """Enter the public demo as one of the demo people. A visitor who changes person keeps their space."""
    if not settings.demo_login:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if body.user_id not in {u.user_id for u in DEMO_USERS}:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown demo person")
    found = find_user(body.user_id)
    if found is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "The demo is not set up yet")
    space = None
    if authorization and authorization.startswith("Bearer "):
        try:
            space = user_from_token(authorization.removeprefix("Bearer ")).space
        except InvalidToken:
            pass
    user = found[0].model_copy(update={"space": space if space and space != "main" else new_space()})
    return TokenResponse(access_token=create_access_token(user), user=user)


def get_current_user(token: Annotated[str, Depends(oauth2_scheme)]) -> User:
    """Dependency for protected endpoints: the user (and team) come only from the token."""
    try:
        return user_from_token(token)
    except InvalidToken:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token", headers=UNAUTHORIZED)


CurrentUser = Annotated[User, Depends(get_current_user)]


@router.get("/me", response_model=User)
def me(user: CurrentUser) -> User:
    return user

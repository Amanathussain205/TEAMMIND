"""POST /auth/login -> JWT with user_id and team_id. GET /auth/me -> the current user.

On the public site (DEMO_LOGIN=true) only accounts people created themselves can log in
(app/api/accounts.py). The demo company's people cannot: they do not exist there.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel

from app.core.auth import (
    InvalidToken,
    User,
    authenticate,
    create_access_token,
    user_from_token,
)
from app.core.config import settings
from app.core.google import google_ready
from app.core.limits import login_failures
from app.core.mail import mail_ready

router = APIRouter(prefix="/auth", tags=["auth"])

# Lets the "Authorize" button in /docs log in with a username and password.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")

UNAUTHORIZED = {"WWW-Authenticate": "Bearer"}


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: User


def address_of(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.post("/login", response_model=TokenResponse)
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], request: Request) -> TokenResponse:
    username, address = form.username.strip().lower()[:254], address_of(request)
    if settings.demo_login and "@" not in username:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Log in with your email address")
    login_failures(address, username, failed=False)
    user = authenticate(username, form.password)
    if user is None:
        login_failures(address, username, failed=True)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password" if settings.demo_login else "Incorrect username or password", headers=UNAUTHORIZED)
    return TokenResponse(access_token=create_access_token(user), user=user)


@router.get("/options")
def options() -> dict:
    """What the opening page offers: accounts on the public site, or only a username and password."""
    if not settings.demo_login:
        return {"accounts": False}
    return {"accounts": True, "email": mail_ready(),
            "google": f"{settings.site_url}/auth/google/start" if google_ready() else None}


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

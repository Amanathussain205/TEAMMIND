"""Continue with Google: the OpenID Connect code flow, run by the server.

1. `start` sends the browser to Google with a random state, nonce and PKCE challenge.
2. Google sends the browser back with a one-time code, and `finish` exchanges it for the person's
   identity directly with Google. The website never loads a Google script or sees a Google token.

What must survive between the steps is kept in signed cookies, so any server instance can continue.
"""

import base64
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
import jwt
from pydantic import BaseModel

from app.core.auth import ALGORITHM
from app.core.config import settings

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ISSUERS = ["https://accounts.google.com", "accounts.google.com"]
COOKIE_MINUTES = 10


class GoogleError(Exception):
    """Signing in with Google failed or was cancelled."""


class GoogleIdentity(BaseModel):
    sub: str  # Google's permanent ID of the person; an email address can change
    email: str
    name: str
    # Google itself runs this mailbox (Gmail or Workspace), so it is sure who owns it today.
    owns_email: bool


def google_ready() -> bool:
    return bool(settings.google_client_id and settings.google_client_secret)


def _redirect_uri() -> str:
    return f"{settings.site_url}/auth/google/callback"


def seal(purpose: str, data: dict) -> str:
    """Signed cookie content. The audience keeps it from ever being accepted as a login token."""
    expires = datetime.now(timezone.utc) + timedelta(minutes=COOKIE_MINUTES)
    return jwt.encode({**data, "aud": purpose, "exp": expires}, settings.jwt_secret, algorithm=ALGORITHM)


def unseal(purpose: str, cookie: str | None) -> dict:
    try:
        return jwt.decode(cookie or "", settings.jwt_secret, algorithms=[ALGORITHM], audience=purpose,
                          options={"require": ["exp", "aud"]})
    except jwt.PyJWTError as error:
        raise GoogleError("Signing in with Google took too long. Please try again.") from error


def start() -> tuple[str, str]:
    """Google's sign-in address, and the cookie `finish` needs."""
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = urlencode({
        "client_id": settings.google_client_id, "redirect_uri": _redirect_uri(), "response_type": "code",
        "scope": "openid email profile", "state": state, "nonce": nonce, "prompt": "select_account",
        "code_challenge": challenge, "code_challenge_method": "S256",
    })
    return f"{AUTH_URL}?{query}", seal("google-state", {"state": state, "nonce": nonce, "verifier": verifier})


def finish(code: str | None, state: str | None, cookie: str | None) -> GoogleIdentity:
    saved = unseal("google-state", cookie)
    # Without this check, another site could sign a visitor in to the attacker's account.
    if not code or not state or not hmac.compare_digest(saved["state"].encode(), state.encode()):
        raise GoogleError("Google sign-in was cancelled")
    try:
        response = httpx.post(TOKEN_URL, timeout=15, data={
            "code": code, "client_id": settings.google_client_id, "client_secret": settings.google_client_secret,
            "redirect_uri": _redirect_uri(), "grant_type": "authorization_code", "code_verifier": saved["verifier"],
        })
        response.raise_for_status()
        # The token comes straight from Google over HTTPS, so its signature needs no second check
        # (OpenID Connect Core 3.1.3.7). Who it is for, who made it and its age are still checked.
        claims = jwt.decode(response.json()["id_token"], audience=settings.google_client_id, issuer=ISSUERS, leeway=30,
                            options={"verify_signature": False, "verify_exp": True, "verify_aud": True,
                                     "verify_iss": True, "require": ["exp", "aud", "iss", "sub"]})
    except (httpx.HTTPError, jwt.PyJWTError, KeyError, ValueError) as error:
        raise GoogleError("Google could not confirm who you are") from error
    if not hmac.compare_digest(str(claims.get("nonce", "")).encode(), saved["nonce"].encode()):
        raise GoogleError("Google could not confirm who you are")
    email = str(claims.get("email", "")).strip().lower()
    if not email or claims.get("email_verified") is not True:
        raise GoogleError("Your Google account has no verified email address")
    return GoogleIdentity(sub=claims["sub"], email=email, name=str(claims.get("name") or email.split("@")[0])[:60],
                          owns_email=email.endswith("@gmail.com") or bool(claims.get("hd")))

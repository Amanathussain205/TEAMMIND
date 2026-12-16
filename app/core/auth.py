"""Passwords and JWTs. Users live in PostgreSQL; the token carries user_id and team_id.

team_id always comes from the user's database row, never from the client. Passwords are
stored only as Argon2 hashes, which cannot be turned back into the password.
"""

from datetime import datetime, timedelta, timezone

import jwt
from pwdlib import PasswordHash
from pydantic import BaseModel

from app.core.config import settings
from app.core.database import UserRow, get_session

ALGORITHM = "HS256"
_hasher = PasswordHash.recommended()
# Checked when the username is unknown, so both cases take equally long and the response
# time does not reveal which usernames exist.
_DUMMY_HASH = _hasher.hash("no-such-user")


class User(BaseModel):
    user_id: str
    name: str
    team_id: str


class InvalidToken(Exception):
    """The token is missing, expired, tampered with, or names an unknown user."""


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def find_user(user_id: str) -> tuple[User, str] | None:
    """The user and their password hash from the database, or None."""
    with get_session() as session:
        row = session.get(UserRow, user_id)
        if row is None:
            return None
        return User(user_id=row.user_id, name=row.name, team_id=row.team_id), row.password_hash


def authenticate(username: str, password: str) -> User | None:
    """Return the user if the username and password are correct, else None."""
    found = find_user(username.strip().lower())
    user, password_hash = found or (None, _DUMMY_HASH)
    return user if _hasher.verify(password, password_hash) else None


def create_access_token(user: User) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user.user_id,
        "team_id": user.team_id,
        "iat": now,
        "exp": now + timedelta(minutes=settings.jwt_expire_minutes),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)


def user_from_token(token: str) -> User:
    """Verify the token and return its user. Raises InvalidToken on any problem."""
    try:
        payload = jwt.decode(
            token, settings.jwt_secret, algorithms=[ALGORITHM], options={"require": ["sub", "exp"]}
        )
    except jwt.PyJWTError as error:
        raise InvalidToken(str(error)) from error

    found = find_user(payload["sub"])
    # The team in the token must still match the user's team in the database.
    if found is None or payload.get("team_id") != found[0].team_id:
        raise InvalidToken("Unknown user or team mismatch")
    return found[0]

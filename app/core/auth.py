"""Passwords and JWTs. Users live in PostgreSQL; the token carries user_id and team_id.

team_id always comes from the user's database row, never from the client. Passwords are
stored only as Argon2 hashes, which cannot be turned back into the password.
"""

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from pwdlib import PasswordHash
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.config import settings
from app.core.database import LEAD, MEMBER, AccountRow, OrganizationRow, UserRow, get_session

ALGORITHM = "HS256"
# IDs of accounts people created themselves start with this. The website relies on it too.
ACCOUNT_PREFIX = "acc-"
# Who leads each team of the demo company. Its people have no account row that could say so.
DEMO_LEADS = {"bilal", "ayesha", "zara"}
_hasher = PasswordHash.recommended()
# Checked when the username is unknown, so both cases take equally long and the response
# time does not reveal which usernames exist.
_DUMMY_HASH = _hasher.hash("no-such-user")


class User(BaseModel):
    user_id: str
    name: str
    team_id: str
    # "main" for the demo people; a random ID for each organization. Always read from the database, like the role.
    space: str = Field(default="main", exclude=True)
    role: str = MEMBER
    is_admin: bool = False
    organization: str | None = None  # its name; the demo people have none

    @property
    def owner(self) -> str:
        """Who private things (chats, preferences) belong to."""
        return f"{self.space}:{self.user_id}"

    @property
    def is_visitor(self) -> bool:
        return self.space != "main"


def new_space() -> str:
    return "v" + secrets.token_hex(12)


class InvalidToken(Exception):
    """The token is missing, expired, tampered with, or names an unknown user."""


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def password_fits(password: str, password_hash: str) -> bool:
    return _hasher.verify(password, password_hash)


def _stamp(password_hash: str) -> str:
    """A short fingerprint for the token. After a password change it no longer matches, so older logins end."""
    return hmac.new(settings.jwt_secret.encode(), f"stamp:{password_hash}".encode(), hashlib.sha256).hexdigest()[:16]


def find_user(user_id: str) -> tuple[User, str] | None:
    """The user and their password hash from the database, or None. Self-made accounts count only on the public site."""
    with get_session() as session:
        found = session.execute(select(UserRow, AccountRow, OrganizationRow.name)
                                .outerjoin(AccountRow, AccountRow.user_id == UserRow.user_id)
                                .outerjoin(OrganizationRow, OrganizationRow.space == AccountRow.space)
                                .where(UserRow.user_id == user_id)).first()
        if found is None or (found.AccountRow and not settings.demo_login):
            return None
        row, account, organization = found
        own = {"space": account.space, "role": account.role, "is_admin": account.is_admin,
               "organization": organization} if account else {"role": LEAD if row.user_id in DEMO_LEADS else MEMBER}
        return User(user_id=row.user_id, name=row.name, team_id=row.team_id, **own), row.password_hash


def authenticate(username: str, password: str) -> User | None:
    """Return the user if the username and password are correct, else None. For the demo company; accounts use app/core/accounts.py."""
    found = find_user(username.strip().lower())
    user, password_hash = found or (None, _DUMMY_HASH)
    return user if _hasher.verify(password, password_hash) else None


def create_access_token(user: User) -> str:
    now, found = datetime.now(timezone.utc), find_user(user.user_id)
    payload = {
        "sub": user.user_id,
        "team_id": user.team_id,
        "stamp": _stamp(found[1]) if found else "",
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
    if not hmac.compare_digest(str(payload.get("stamp", "")), _stamp(found[1])):
        raise InvalidToken("The password was changed after this login")
    if settings.demo_login and not found[0].is_visitor:
        raise InvalidToken("Only self-made accounts can use the public site")
    return found[0]

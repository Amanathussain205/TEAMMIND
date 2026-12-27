"""The team profile: its fixed form, and how it is kept in the `profiles` table.

A profile says how a team writes and works, never facts such as prices or dates: facts come
from the team's documents, with a citation. Every point names the document and the exact
quote it is based on, so a person can check it.
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.database import ProfileRow, get_session


class Point(BaseModel):
    """One observation about the team."""

    text: str = Field(description="The observation, as one short instruction for a writing assistant")
    document: str = Field(description="Exact title of the document it comes from")
    quote: str = Field(description="Short passage copied word for word from that document, 4 to 30 words")


class KeyTerm(BaseModel):
    """A word or phrase the team uses, with its meaning in this team."""

    term: str
    meaning: str = Field(description="What the team means by it, in one short sentence")
    document: str = Field(description="Exact title of the document it comes from")
    quote: str = Field(description="Short passage copied word for word from that document, 4 to 30 words")


class TeamProfile(BaseModel):
    tone: list[Point] = Field(description="How the team sounds (3 to 5 points)")
    key_terms: list[KeyTerm] = Field(description="The team's own vocabulary (8 to 12 terms)")
    preferences: list[Point] = Field(description="How the team likes work and information handled (4 to 7 points)")
    answer_format: list[Point] = Field(description="Structure, length and layout the team uses (3 to 5 points)")
    avoid: list[Point] = Field(description="Words, claims or habits the team avoids (3 to 6 points)")


# The form's sections in reading order, with their headings.
SECTIONS = {
    "tone": "Tone",
    "key_terms": "Key terms",
    "preferences": "Preferences",
    "answer_format": "Answer format",
    "avoid": "Avoid",
}


class StoredProfile(BaseModel):
    """What the `content` column holds. Only an approved profile may shape answers."""

    status: Literal["draft", "approved"] = "draft"
    model: str
    profile: TeamProfile


def load_profile(team_id: str) -> StoredProfile | None:
    with get_session() as session:
        row = session.get(ProfileRow, team_id)
        return StoredProfile.model_validate(row.content) if row else None


def load_approved(team_id: str) -> TeamProfile | None:
    """The profile that may shape answers: None while a team has no profile or only a draft.

    Profiles describe the demo company's teams, so accounts on the public site have none.
    """
    if settings.demo_login:
        return None
    stored = load_profile(team_id)
    return stored.profile if stored and stored.status == "approved" else None


def save_profile(team_id: str, stored: StoredProfile) -> None:
    with get_session() as session:
        session.merge(ProfileRow(team_id=team_id, content=stored.model_dump()))
        session.commit()

"""Turn a team's approved profile into the style section of the answering prompt.

The documents decide what an answer says; this section only decides how it says it.
"""

from app.profiles.live import approved_profile
from app.profiles.store import SECTIONS, TeamProfile, load_approved
from app.retrieval.retriever import MAIN

STYLE_INTRO = """How the {team_name} team writes and works (style only):
- The rules above always win over a style point.
- Use a style point only where it fits the request. Do not add sections or fields that nobody asked for.
- This section is not a source of facts: take facts only from the context, and never cite this section."""


def format_style(profile: TeamProfile, team_name: str) -> str:
    """The section as text. Only the points go in: their quotes can hold dates, prices and client names."""
    lines = [STYLE_INTRO.format(team_name=team_name)]
    for section, title in SECTIONS.items():
        lines += ["", f"{title}:"]
        for point in getattr(profile, section):
            lines.append(f"- {point.term}: {point.meaning}" if section == "key_terms" else f"- {point.text}")
    return "\n".join(lines)


def style_section(team_id: str, team_name: str, space: str = MAIN) -> str:
    """The team's style section, or "" when it has no approved profile (a draft never reaches a prompt)."""
    profile = load_approved(team_id) if space == MAIN else approved_profile(space, team_id)
    return format_style(profile, team_name) if profile else ""

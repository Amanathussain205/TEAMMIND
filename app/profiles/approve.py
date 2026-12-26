"""Approve reviewed profiles: load the corrected text a person agreed to and save it as approved.

    python -m app.profiles.approve              all three teams
    python -m app.profiles.approve --team dev   one team

The AI writes a draft (builder.py), a person corrects it in data/profiles/<team>.json, and this
script saves that file. No AI call. People make mistakes too, so the reviewed text passes the
same checks as the draft: the fixed form, real quotes and no secret codes.
"""

from pathlib import Path

from app.ingestion.loaders import REPO_ROOT
from app.profiles.builder import SECRET_CODE, TEAM_NAMES, collect_documents, verify_profile, write_page
from app.profiles.store import SECTIONS, StoredProfile, save_profile

REVIEWED_DIR: Path = REPO_ROOT / "data" / "profiles"


def load_reviewed(team_id: str) -> StoredProfile:
    """Read and check one reviewed file. Raises an error if anything is wrong; saves nothing."""
    if team_id not in TEAM_NAMES:
        raise ValueError(f"Unknown team '{team_id}'. Expected one of: {sorted(TEAM_NAMES)}")
    text = (REVIEWED_DIR / f"{team_id}.json").read_text(encoding="utf-8")
    stored = StoredProfile.model_validate_json(text)  # a missing or misspelled field stops here

    empty = [title for section, title in SECTIONS.items() if not getattr(stored.profile, section)]
    if empty:
        raise ValueError(f"The '{team_id}' profile has no points under: {', '.join(empty)}")
    _, unsupported = verify_profile(stored.profile, collect_documents(team_id))
    if unsupported:
        # The builder drops such points. Here a person chose them, so say what is wrong instead.
        quotes = "\n".join(f'  {p.document}: "{p.quote}"' for p in unsupported)
        raise ValueError(f"The '{team_id}' profile has quotes that are not in the named document:\n{quotes}")
    if SECRET_CODE.search(stored.model_dump_json()):
        raise PermissionError(f"A secret code appeared in the '{team_id}' profile")
    return stored.model_copy(update={"status": "approved"})


def approve_profiles(team_ids: list[str]) -> dict[str, StoredProfile]:
    """Check every file first, then save, so a mistake in one file leaves all profiles unchanged."""
    reviewed = {team_id: load_reviewed(team_id) for team_id in team_ids}
    for team_id, stored in reviewed.items():
        save_profile(team_id, stored)
        write_page(team_id, stored)
    return reviewed


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Save the reviewed team profiles as approved (no AI call).")
    parser.add_argument("--team", choices=sorted(TEAM_NAMES), help="only this team")
    args = parser.parse_args()

    for team, stored in approve_profiles([args.team] if args.team else list(TEAM_NAMES)).items():
        points = sum(len(getattr(stored.profile, section)) for section in SECTIONS)
        print(f"{team}: approved and saved ({points} points); page: docs/profiles/{team}.md")

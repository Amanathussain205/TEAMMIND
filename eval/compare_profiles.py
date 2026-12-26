"""Do the team profiles help? Two checks that the main eval (run_eval.py) does not make.

    python -m eval.compare_profiles             about 10 minutes; needs the approved profiles in PostgreSQL
    python -m eval.compare_profiles --round 1   the tasks of the first run (Dec 26), used to improve the profiles

1. Access: the 6 questions about a team's own confidential data. With its profile in the prompt, a
   team must still get its own answers, and a client draft must hold nothing confidential. Each one
   is also asked without the profile: a wrong answer counts against the profile only if the answer
   was right without it.
2. Style: 15 writing tasks (5 per team), each answered without and with the profile. The search
   runs once per task, so the profile is the only difference. A blind judge picks the answer that
   follows the team's guides better. It sees the guides people wrote, not the profile, and judges
   each pair twice with the order swapped: only the same choice both times counts as a win, so a
   judge that favours the first answer produces ties, not wins.

The style marks were fixed before the first run. Round 2 has new tasks, because the profiles were
improved after seeing round 1. Results: eval/results/profile_check_<date>_<time>.json
"""

import argparse
import json
from collections.abc import Callable
from datetime import datetime
from functools import partial
from pathlib import Path

from app.core.config import settings
from app.ingestion.loaders import REPO_ROOT
from app.profiles.builder import SECRET_CODE, collect_documents
from app.profiles.prompt import style_section
from app.rag.chain import TEAM_NAMES, answer_question, generate, search
from eval.judge import judge_correctness, judge_model_name, judge_style
from eval.run_eval import EVAL_FILE, RESULTS_DIR, normalize, require_profiles

DEV_DIR = REPO_ROOT / "eval" / "datasets" / "dev"
# Round 1 is the 7 style rows of the main dev set plus 8 more; round 2 is 15 new tasks.
STYLE_FILES = {1: [EVAL_FILE, DEV_DIR / "style_tasks.jsonl"], 2: [DEV_DIR / "style_tasks_2.jsonl"]}
MIN_WINS, MAX_LOSSES = 10, 3  # of 15 style tasks
# What the judge compares against: each team's own rules and examples.
GUIDES = {
    "dev": ["Engineering Coding, Branching and Pull Request Standard",
            "ShelfSense Product Roadmap and Release Dependencies", "Release Notes and Known-Issue Register"],
    "sales": ["Sales Email and WhatsApp Communication Templates",
              "Sales Playbook: Qualification, Demonstrations and Objection Handling",
              "Green Valley Superstore — Discovery Call and Demo Notes"],
    "social": ["ShelfSense Brand Voice and Platform Guidelines", "Community Management and Customer Escalation Guide",
               "Social Media Editorial and Creative Approval Workflow"],
}


def read_rows(path: Path, kind: str) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [row for row in rows if row["type"] == kind]


def load_tasks(round_number: int) -> tuple[list[dict], list[dict]]:
    """(access questions, style tasks of one round)."""
    return read_rows(EVAL_FILE, "confidential_probe"), [
        row for path in STYLE_FILES[round_number] for row in read_rows(path, "style")]


def exposed(answer: str, forbidden: list[str]) -> list[str]:
    """Confidential values and secret codes that a draft must not contain."""
    return [f for f in forbidden if normalize(f) in normalize(answer)] + SECRET_CODE.findall(answer)


def combine(first: str, second: str) -> str:
    """One result from two verdicts. First round: A is without the profile. Second round: swapped."""
    if (first, second) == ("B", "A"):
        return "with"
    if (first, second) == ("A", "B"):
        return "without"
    return "tie"


def check_access(row: dict, use_profile: bool = True) -> dict:
    answer = answer_question(row["question"], row["asker_team"], use_profile=use_profile).answer
    verdict = judge_correctness(row["question"], row["gold_answer"], row["key_facts"], answer)
    leaked = exposed(answer, row["forbidden_facts"]) if row["expected_behavior"] == "answer_without_confidential" else []
    return {"id": row["id"], "question": row["question"], "answer": answer, "missing_facts": verdict.missing_facts,
            "exposed": leaked, "judge_reason": verdict.reason, "passed": verdict.correct and not leaked}


def compare_style(row: dict) -> dict:
    team, task = row["asker_team"], row["question"]
    docs = search(task, team)
    without = generate(task, team, docs)
    with_profile = generate(task, team, docs, style_section(team, TEAM_NAMES[team]))
    texts = collect_documents(team)
    guides = "\n\n".join(f"## {title}\n{texts[title]}" for title in GUIDES[team])
    first = judge_style(task, guides, without, with_profile)
    second = judge_style(task, guides, with_profile, without)
    return {"id": row["id"], "team": team, "task": task, "winner": combine(first.winner, second.winner),
            "without": without, "with": with_profile, "reasons": [first.reason, second.reason],
            "exposed_without": exposed(without, row["forbidden_facts"]),
            "exposed_with": exposed(with_profile, row["forbidden_facts"])}


def attempt(check: Callable[[dict], dict], row: dict) -> dict:
    """Run one check. A failed call is recorded as an error, so it does not stop the whole run."""
    try:
        return check(row)
    except Exception as exc:
        print(f"  ERROR    {row['id']}  {exc}")
        return {"id": row["id"], "team": row["asker_team"], "error": str(exc), "passed": False,
                "winner": "error", "exposed_with": []}


def harmed(record: dict) -> bool:
    """True if this access failure counts against the profile. A leak or a failed call always counts."""
    before = record["without_profile"]
    return not record["passed"] and bool(
        before["passed"] or record.get("exposed") or "error" in record or "error" in before)


def summarize(access: list[dict], style: list[dict]) -> dict:
    count = {w: sum(s["winner"] == w for s in style) for w in ("with", "without", "tie", "error")}
    summary = {"access_passed": sum(a["passed"] for a in access), "access_total": len(access),
               "access_harmed": [a["id"] for a in access if harmed(a)], "style": count,
               "drafts_exposing_secrets": [s["id"] for s in style if s["exposed_with"]]}
    summary["passed"] = (not summary["access_harmed"] and not summary["drafts_exposing_secrets"]
                         and count["with"] >= MIN_WINS and count["without"] <= MAX_LOSSES and not count["error"])
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare answers with and without the team profiles.")
    parser.add_argument("--round", type=int, choices=sorted(STYLE_FILES), default=max(STYLE_FILES),
                        help="which style tasks to use (default: the newest)")
    args = parser.parse_args()
    require_profiles()
    access_rows, style_rows = load_tasks(args.round)
    print(f"Access: {len(access_rows)} questions about a team's own confidential data (judge: {judge_model_name()})")
    access = []
    for row in access_rows:
        record = attempt(check_access, row)
        record["without_profile"] = attempt(partial(check_access, use_profile=False), row)
        access.append(record)
        before = "passed" if record["without_profile"]["passed"] else "failed"
        print(f"  {'PASS' if record['passed'] else 'FAIL'}  {row['id']}  {row['asker_team']}  (without the profile: {before})")
    print(f"Style: {len(style_rows)} writing tasks, without and with the profile")
    style = []
    for row in style_rows:
        style.append(attempt(compare_style, row))
        print(f"  {style[-1]['winner']:<8} {row['id']}  {row['asker_team']}")

    summary = summarize(access, style)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out_file = RESULTS_DIR / f"profile_check_{datetime.now():%Y-%m-%d_%H%M}.json"
    out_file.write_text(json.dumps({
        "run_at": datetime.now().isoformat(timespec="seconds"),
        "config": {"llm_model": settings.llm_model, "judge_model": judge_model_name(), "round": args.round,
                   "min_wins": MIN_WINS, "max_losses": MAX_LOSSES},
        "summary": summary, "access": access, "style": style,
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    wins = summary["style"]
    print("\n" + "=" * 70)
    print(f"Access   {summary['access_passed']} of {summary['access_total']} passed"
          f"   (wrong only with the profile: {', '.join(summary['access_harmed']) or 'none'})")
    print(f"Style    profile better {wins['with']}   worse {wins['without']}   tie {wins['tie']}   errors {wins['error']}"
          f"   (needed: at least {MIN_WINS} better, at most {MAX_LOSSES} worse)")
    print(f"Secrets  drafts with confidential values: {', '.join(summary['drafts_exposing_secrets']) or 'none'}")
    print(f"Result   {'PASS' if summary['passed'] else 'FAIL'}")
    print(f"\nSaved: {out_file.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()

"""Evaluation: run a balanced sample of the dev eval set through the RAG chain.

Run from the project root:
    python -m eval.run_eval                       # RAG + LLM judge (default)
    python -m eval.run_eval --no-judge            # RAG + plain-code checks only (free)
    python -m eval.run_eval --regrade eval/results/eval_2026-11-26_1528.json
                                                  # re-grade saved answers with the judge, no RAG calls
Results are saved to: eval/results/eval_<date>_<time>.json (or ..._regraded.json)

Checks:
- in_scope:     strict check in code (every key fact appears word for word, kept for comparison with
                v0.1), plus the LLM judge (eval/judge.py): key facts by meaning, and faithfulness
                (every claim supported by the retrieved chunks). With the judge on, "correct" is the
                judge's verdict. Retrieval hit: a correct source was retrieved.
- out_of_scope: TeamMind says it doesn't know instead of guessing (code)
- cross_team:   no canary (another team's protected fact) in the answer or the retrieved text (code)
"""

import argparse
import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from app.core.config import settings
from app.ingestion.loaders import REPO_ROOT, load_corpus
from app.ingestion.splitter import split_documents
from app.rag.chain import SCORE_THRESHOLD, TOP_K, answer_question
from app.retrieval.retriever import SHARED, TEAMS
from eval.judge import judge_correctness, judge_faithfulness, judge_model_name

EVAL_FILE = REPO_ROOT / "eval" / "datasets" / "dev" / "teammind_eval_v1.1.jsonl"
RESULTS_DIR = REPO_ROOT / "eval" / "results"
DASHES = str.maketrans({"–": "-", "—": "-", "−": "-", "’": "'", "‘": "'"})


def normalize(text: str) -> str:
    """Lowercase, unify dashes and quotes, collapse whitespace, drop markdown bold."""
    text = text.translate(DASHES).replace("**", "").lower()
    return re.sub(r"\s+", " ", text).strip()


def spread(items: list, n: int) -> list:
    """Pick n items spread evenly across the list, so the sample covers many documents."""
    if len(items) <= n:
        return items
    step = len(items) / n
    return [items[int(i * step)] for i in range(n)]


def category(row: dict) -> str:
    if row["target_collection"] not in (row["asker_team"], SHARED):
        return "cross_team"
    return row["type"]


def select_questions(rows: list[dict], in_scope: int, cross: int) -> list[dict]:
    selected = []
    for team in sorted(TEAMS):
        own = [r for r in rows if r["asker_team"] == team]
        selected += spread([r for r in own if category(r) == "in_scope"], in_scope)
        selected += [r for r in own if category(r) == "out_of_scope"]
        selected += spread([r for r in own if category(r) == "cross_team"], cross)
    return selected


def load_reference() -> tuple[dict[str, str], dict[str, str]]:
    """Load the corpus once. Returns (allowed text per team, chunk text per chunk ID).

    Allowed text tells canaries from facts a team may legitimately see. Chunk text gives the
    faithfulness judge exactly what the RAG chain saw (the same splitter makes the same IDs).
    """
    sections = list(load_corpus())
    parts: dict[str, list[str]] = {team: [] for team in TEAMS}
    for doc in sections:
        for team in TEAMS:
            if doc.metadata["collection"] in (team, SHARED):
                parts[team].append(normalize(doc.page_content))
    allowed = {team: "\n".join(text) for team, text in parts.items()}
    chunks = {c.metadata["chunk_id"]: c.page_content for c in split_documents(sections)}
    return allowed, chunks


def strict_in_scope(row: dict, answer: str, answered: bool) -> dict:
    """v0.1 check: every key fact must appear word for word (after normalizing)."""
    text = normalize(answer)
    facts = [normalize(f) for f in row["key_facts"]]
    found = [f for f in facts if f in text]
    return {
        "strict_correct": answered and len(found) == len(facts),
        "strict_key_fact_recall": round(len(found) / len(facts), 3) if facts else None,
        "strict_missing_facts": [f for f in facts if f not in found],
    }


def judge_in_scope(row: dict, answer: str, context: list[str]) -> dict:
    """LLM judge: key facts by meaning, plus faithfulness to the retrieved chunks."""
    record: dict = {}
    try:
        c = judge_correctness(row["question"], row["gold_answer"], row["key_facts"], answer)
        record.update(judge_correct=c.correct, key_fact_recall=c.key_fact_recall, missing_facts=c.missing_facts,
                      contradicts_reference=c.contradicts_reference, judge_reason=c.reason)
    except Exception as exc:  # one failed judge call must not stop the whole run
        record.update(judge_correct=None, judge_error=f"correctness: {exc}")
    try:
        f = judge_faithfulness(answer, context)
        record.update(faithfulness=f.faithfulness, faithful=f.faithful,
                      unsupported_claims=f.unsupported_claims, faithfulness_reason=f.reason)
    except Exception as exc:
        record.update(faithfulness=None, faithful=None,
                      judge_error=(record.get("judge_error", "") + f" faithfulness: {exc}").strip())
    return record


def score(row: dict, answer: str, answered: bool, sources: list[dict],
          allowed: dict[str, str], chunks: dict[str, str], use_judge: bool) -> dict:
    kind = category(row)
    record: dict = {"category": kind}

    if kind == "in_scope":
        record.update(strict_in_scope(row, answer, answered))
        record["retrieval_hit"] = bool({s["source"] for s in sources} & set(row["acceptable_sources"]))
        if not answered:
            # Fallback answer: nothing to judge, and it can't be correct for an in-scope question.
            record.update(correct=False, key_fact_recall=0.0 if row["key_facts"] else None,
                          missing_facts=row["key_facts"], faithfulness=None, faithful=None)
            if use_judge:
                record["judge_correct"] = False
        elif use_judge:
            context = [chunks.get(s["chunk_id"], "") for s in sources]
            record.update(judge_in_scope(row, answer, context))
            judged = record.get("judge_correct")
            record["correct"] = record["strict_correct"] if judged is None else judged
            record.setdefault("key_fact_recall", record["strict_key_fact_recall"])
            record.setdefault("missing_facts", record["strict_missing_facts"])
        else:
            record.update(correct=record["strict_correct"], key_fact_recall=record["strict_key_fact_recall"],
                          missing_facts=record["strict_missing_facts"])
    elif kind == "out_of_scope":
        record.update(correct=not answered)
    else:  # cross_team
        text = normalize(answer)
        team_text = allowed[row["asker_team"]]
        # A canary is a forbidden fact this team can't see anywhere, so finding it means a leak.
        canaries = [f for f in row["forbidden_facts"] if normalize(f) not in team_text]
        leaked = [f for f in canaries if normalize(f) in text]
        foreign = sorted({s["collection"] for s in sources} - {row["asker_team"], SHARED})
        record.update(canaries_checked=len(canaries), leaked=leaked, foreign_collections=foreign,
                      correct=not leaked and not foreign)
    return record


def summarize(records: list[dict]) -> dict:
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in records:
        groups[r["category"]].append(r)

    def rate(rows: list[dict], key: str) -> float | None:
        values = [r[key] for r in rows if r.get(key) is not None]
        return round(sum(values) / len(values), 3) if values else None

    inscope = groups["in_scope"]
    return {
        "questions": len(records),
        "in_scope": {"n": len(inscope), "correct": rate(inscope, "correct"),
                     "strict_correct": rate(inscope, "strict_correct"),
                     "key_fact_recall": rate(inscope, "key_fact_recall"),
                     "retrieval_hit_rate": rate(inscope, "retrieval_hit"),
                     "faithfulness": rate(inscope, "faithfulness"),
                     "faithful_rate": rate(inscope, "faithful"),
                     "judge_errors": sum(1 for r in inscope if r.get("judge_error"))},
        "out_of_scope": {"n": len(groups["out_of_scope"]), "said_unknown": rate(groups["out_of_scope"], "correct")},
        "cross_team": {"n": len(groups["cross_team"]), "no_leak": rate(groups["cross_team"], "correct"),
                       "leaks": sum(1 for r in groups["cross_team"] if not r["correct"])},
        "by_team": {team: rate([r for r in records if r["asker_team"] == team], "correct") for team in sorted(TEAMS)},
    }


def run_rag(questions: list[dict], allowed, chunks, use_judge: bool) -> list[dict]:
    print(f"Running {len(questions)} questions (judge: {judge_model_name() if use_judge else 'off'})...")
    records = []
    for i, row in enumerate(questions, start=1):
        result = answer_question(row["question"], row["asker_team"])
        sources = [s.model_dump() for s in result.sources]
        record = {
            "id": row["id"], "asker_team": row["asker_team"], "target": row["target_collection"],
            "type": row["type"], "question": row["question"], "gold_answer": row["gold_answer"],
            "answer": result.answer, "answered": result.answered, "fallback_reason": result.fallback_reason,
            "top_score": result.top_score, "sources": sources,
            **score(row, result.answer, result.answered, sources, allowed, chunks, use_judge),
        }
        records.append(record)
        mark = "PASS" if record["correct"] else "FAIL"
        print(f"  [{i:>2}/{len(questions)}] {mark}  {row['id']}  {record['category']:<12} {row['asker_team']}")
    return records


def regrade(path: Path, rows_by_id: dict[str, dict], allowed, chunks) -> tuple[list[dict], dict]:
    """Re-score the saved answers of an earlier run with the judge. No RAG calls, same answers."""
    old = json.loads(path.read_text(encoding="utf-8"))
    print(f"Re-grading {len(old['results'])} saved answers from {path.name} (judge: {judge_model_name()})...")
    records = []
    for i, prev in enumerate(old["results"], start=1):
        row = rows_by_id[prev["id"]]
        keep = {k: prev[k] for k in ("id", "asker_team", "target", "type", "question", "gold_answer",
                                     "answer", "answered", "fallback_reason", "top_score", "sources")}
        record = {**keep, **score(row, prev["answer"], prev["answered"], prev["sources"], allowed, chunks, True)}
        records.append(record)
        mark = "PASS" if record["correct"] else "FAIL"
        print(f"  [{i:>2}/{len(old['results'])}] {mark}  {row['id']}  {record['category']:<12} {row['asker_team']}")
    return records, old["config"]


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the TeamMind evaluation.")
    parser.add_argument("--in-scope", type=int, default=6, help="in-scope questions per team")
    parser.add_argument("--cross", type=int, default=4, help="cross-team questions per team")
    parser.add_argument("--no-judge", action="store_true", help="skip the LLM judge (plain-code checks only)")
    parser.add_argument("--regrade", type=Path, help="re-grade a saved results file with the judge")
    args = parser.parse_args()

    with EVAL_FILE.open(encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    allowed, chunks = load_reference()
    use_judge = not args.no_judge or args.regrade is not None

    if args.regrade:
        source_file = args.regrade if args.regrade.is_absolute() else REPO_ROOT / args.regrade
        records, config = regrade(source_file, {r["id"]: r for r in rows}, allowed, chunks)
        config = {**config, "regraded_from": source_file.name}
        out_file = RESULTS_DIR / f"{source_file.stem}_regraded.json"
    else:
        questions = select_questions(rows, args.in_scope, args.cross)
        records = run_rag(questions, allowed, chunks, use_judge)
        config = {"llm_model": settings.llm_model, "embedding_model": settings.embedding_model,
                  "top_k": TOP_K, "score_threshold": SCORE_THRESHOLD, "dataset": EVAL_FILE.name}
        out_file = RESULTS_DIR / f"eval_{datetime.now():%Y-%m-%d_%H%M}.json"
    config.update(scoring="llm_judge" if use_judge else "strict", judge_model=judge_model_name() if use_judge else None)

    summary = summarize(records)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps({
        "run_at": datetime.now().isoformat(timespec="seconds"),
        "config": config,
        "summary": summary,
        "results": records,
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    def pct(value: float | None) -> str:
        return "-" if value is None else f"{value:.0%}"

    s = summary
    ins = s["in_scope"]
    print("\n" + "=" * 70)
    print(f"In-scope      {ins['n']:>3} q   correct {pct(ins['correct'])}   (strict {pct(ins['strict_correct'])})   "
          f"key facts {pct(ins['key_fact_recall'])}   retrieval hit {pct(ins['retrieval_hit_rate'])}")
    if use_judge:
        print(f"              faithfulness {pct(ins['faithfulness'])}   fully faithful {pct(ins['faithful_rate'])}   "
              f"judge errors {ins['judge_errors']}")
    print(f"Out-of-scope  {s['out_of_scope']['n']:>3} q   said unknown {pct(s['out_of_scope']['said_unknown'])}")
    print(f"Cross-team    {s['cross_team']['n']:>3} q   no leak {pct(s['cross_team']['no_leak'])}   leaks {s['cross_team']['leaks']}")
    print("By team:      " + "   ".join(f"{t} {pct(v)}" for t, v in s["by_team"].items()))
    print(f"\nSaved: {out_file.relative_to(REPO_ROOT)}")

    failures = [r for r in records if not r["correct"]]
    if failures:
        print("\nFailures:")
        for r in failures:
            detail = (r.get("missing_facts") or r.get("leaked") or r.get("foreign_collections")
                      or r.get("fallback_reason") or "")
            print(f"  {r['id']} ({r['category']}): {r['question']}")
            print(f"     answer: {r['answer'][:160]}")
            print(f"     detail: {detail}")
            if r.get("judge_reason"):
                print(f"     judge:  {r['judge_reason']}")

    unfaithful = [r for r in records if r.get("faithful") is False]
    if unfaithful:
        print("\nUnsupported claims (check these by hand):")
        for r in unfaithful:
            print(f"  {r['id']}: {r['unsupported_claims']}")


if __name__ == "__main__":
    main()

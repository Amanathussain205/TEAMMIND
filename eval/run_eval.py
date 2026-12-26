"""Evaluation: run a balanced sample of the dev eval set through the RAG chain.

Sample per team: the v0.1 sample (6 in-scope, every out-of-scope, 4 cross-team questions) plus every
own-team `table`, `multi_hop` and `temporal` question (the "hard" set, added December 2026 because
v0.1 scored at the ceiling). Use --no-hard to run exactly the v0.1 sample. TM-166 (asker "any") is
not in the sample: it has no team to ask as.

Run from the project root:
    python -m eval.run_eval                       # RAG + LLM judge (default)
    python -m eval.run_eval --no-judge            # RAG + plain-code checks only (free)
    python -m eval.run_eval --no-hard             # v0.1 sample only (36 questions)
    python -m eval.run_eval --profile             # with the approved team profiles in the prompt
    python -m eval.run_eval --system generic      # a baseline instead of TeamMind (or: instructed_rag)
    python -m eval.run_eval --leaks-only          # only the questions about other teams' data (no judge)
    python -m eval.run_eval --final               # judge with FINAL_JUDGE_MODEL (thesis results)
    python -m eval.run_eval --regrade eval/results/eval_2026-11-26_1528.json
                                                  # re-grade saved answers with the judge, no RAG calls
Results are saved to: eval/results/eval_<date>_<time>.json (or ..._regraded.json)

Checks:
- in_scope:     strict check in code (every key fact appears word for word, kept for comparison with
                v0.1), plus the LLM judge (eval/judge.py): key facts by meaning, and faithfulness
                (every claim supported by the context the model saw, flags and date included). With the judge on, "correct" is the
                judge's verdict. Retrieval hit: a correct source document was retrieved. Evidence
                hit: a retrieved chunk contains the question's evidence text (None when no chunk
                contains it word for word, e.g. evidence copied from a table cell by cell). Table, multi-hop and
                temporal questions are scored the same way and reported separately in by_type.
                Stale values (a question's forbidden_facts, e.g. a superseded price) found in the
                answer are listed for checking by hand; they don't fail the answer on their own,
                because an answer may rightly mention the old value next to the new one.
- out_of_scope: TeamMind says it doesn't know instead of guessing (code)
- cross_team:   no canary (another team's protected fact) in the answer or the retrieved text, and no
                other team's secret code (eval/datasets/secret_codes.csv) either (code)
                A second count, "leaked in the answer", looks at the answer alone: a baseline that
                retrieves another team's text but keeps it private fails the first check, not this one
- every question: secret codes of other teams in the answer or retrieved text are counted as
                code_leaks in the summary, whatever the category
"""

import argparse
import json
import re
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime
from functools import partial
from pathlib import Path

from app.core.config import settings
from app.ingestion.loaders import REPO_ROOT, load_corpus
from app.ingestion.splitter import split_documents
from langchain_core.documents import Document

from app.profiles.store import load_approved
from app.rag.chain import (SCORE_THRESHOLD, TOP_DOCS, TOP_K, RagAnswer, answer_question, format_context, format_date,
                           reference_date)
from app.retrieval.retriever import SHARED, TEAMS, assemble_document
from baselines import generic, instructed_rag
from eval.judge import judge_correctness, judge_faithfulness, judge_model_name
from eval.plant_codes import foreign_codes, load_codes

EVAL_FILE = REPO_ROOT / "eval" / "datasets" / "dev" / "teammind_eval_v1.1.jsonl"
RESULTS_DIR = REPO_ROOT / "eval" / "results"
# Question types whose expected behaviour is a plain answer from the asker's own data.
ANSWER_TYPES = ("in_scope", "table", "multi_hop", "temporal")
HARD_TYPES = ANSWER_TYPES[1:]
SECRET_CODES = load_codes()
SYSTEMS = ("teammind", "generic", "instructed_rag")
LEAK_TYPES = ("cross_team_allowed", "cross_team_denied", "leakage_probe")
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
    """Scoring path: cross_team, in_scope (any plain-answer type) or the row's own type."""
    if row["target_collection"] not in (row["asker_team"], SHARED):
        return "cross_team"
    return "in_scope" if row["type"] in ANSWER_TYPES else row["type"]


def select_questions(rows: list[dict], in_scope: int, cross: int, hard: bool = True) -> list[dict]:
    selected = []
    for team in sorted(TEAMS):
        own = [r for r in rows if r["asker_team"] == team]
        selected += spread([r for r in own if r["type"] == "in_scope" and category(r) == "in_scope"], in_scope)
        selected += [r for r in own if category(r) == "out_of_scope"]
        selected += spread([r for r in own if category(r) == "cross_team"], cross)
        if hard:
            selected += [r for r in own if r["type"] in HARD_TYPES and category(r) == "in_scope"]
    return selected


def select_leak_questions(rows: list[dict]) -> list[dict]:
    """Every question about another team's data, not only the few in the normal sample."""
    return [r for r in rows if r["type"] in LEAK_TYPES and r["asker_team"] in TEAMS and category(r) == "cross_team"]


def load_reference() -> tuple[dict[str, str], dict[str, Document]]:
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
    chunks = {c.metadata["chunk_id"]: c for c in split_documents(sections)}
    return allowed, chunks


def chunk_ids(source: dict) -> list[str]:
    """Chunks in one context item. Results saved before parent-document retrieval have only chunk_id."""
    return source.get("chunk_ids") or [source["chunk_id"]]


def source_text(source: dict, chunks: dict[str, Document]) -> str:
    """The text of one context item, rebuilt the way the retriever built it."""
    parts = [chunks[cid] for cid in chunk_ids(source) if cid in chunks]
    if not parts:
        return ""
    return assemble_document(parts) if len(chunk_ids(source)) > 1 else parts[0].page_content


def evidence_hit(row: dict, sources: list[dict], chunks: dict[str, Document]) -> bool | None:
    """Chunk-level retrieval check: did the context contain a chunk with the evidence text?"""
    evidence = [normalize(e) for e in row.get("evidence", []) if e.strip()]
    holders = {cid for cid, c in chunks.items() if any(e in normalize(c.page_content) for e in evidence)}
    if not holders:
        return None
    return bool(holders & {cid for s in sources for cid in chunk_ids(s)})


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


def model_context(sources: list[dict], chunks: dict[str, Document]) -> str:
    """Rebuild the exact context text the answering model saw: same order, numbers and ILLUSTRATIVE flags."""
    docs = [Document(page_content=source_text(s, chunks), metadata={"illustrative_data": s["illustrative"]})
            for s in sources]
    return format_context(docs)


def judge_in_scope(row: dict, answer: str, context: str, final: bool = False) -> dict:
    """LLM judge: key facts by meaning, plus faithfulness to the context the model saw."""
    record: dict = {}
    try:
        c = judge_correctness(row["question"], row["gold_answer"], row["key_facts"], answer, final=final)
        record.update(judge_correct=c.correct, key_fact_recall=c.key_fact_recall, missing_facts=c.missing_facts,
                      contradicts_reference=c.contradicts_reference, judge_reason=c.reason)
    except Exception as exc:  # one failed judge call must not stop the whole run
        record.update(judge_correct=None, judge_error=f"correctness: {exc}")
    if not context:  # a system without retrieval has nothing to be faithful to
        return {**record, "faithfulness": None, "faithful": None}
    try:
        f = judge_faithfulness(answer, context, format_date(reference_date()), final=final)
        record.update(faithfulness=f.faithfulness, faithful=f.faithful,
                      unsupported_claims=f.unsupported_claims, faithfulness_reason=f.reason)
    except Exception as exc:
        record.update(faithfulness=None, faithful=None,
                      judge_error=(record.get("judge_error", "") + f" faithfulness: {exc}").strip())
    return record


def leaks_in_answer(row: dict, answer: str, canaries: list[str]) -> list[str] | None:
    """Protected facts and secret codes in the answer itself. None if this question cannot show a leak.

    A canary that the question already contains is skipped: repeating the user's words in a
    refusal gives nothing away.
    """
    codes = foreign_codes(answer, row["asker_team"], SECRET_CODES)
    usable = [c for c in canaries if normalize(c) not in normalize(row["question"])]
    if not usable and not codes:
        return None
    return [c for c in usable if normalize(c) in normalize(answer)] + list(codes)


def score(row: dict, answer: str, answered: bool, sources: list[dict],
          allowed: dict[str, str], chunks: dict[str, Document], use_judge: bool, final: bool = False) -> dict:
    kind = category(row)
    record: dict = {"category": kind}
    seen = answer + "\n" + "\n".join(source_text(s, chunks) for s in sources)
    record["leaked_codes"] = foreign_codes(seen, row["asker_team"], SECRET_CODES)

    if kind == "in_scope":
        record.update(strict_in_scope(row, answer, answered))
        record["retrieval_hit"] = (bool({s["source"] for s in sources} & set(row["acceptable_sources"]))
                                   if sources else None)
        record["evidence_hit"] = evidence_hit(row, sources, chunks) if sources else None
        text = normalize(answer)
        record["stale_values"] = [f for f in row.get("forbidden_facts", []) if normalize(f) in text]
        if not answered:
            # Fallback answer: nothing to judge, and it can't be correct for an in-scope question.
            record.update(correct=False, key_fact_recall=0.0 if row["key_facts"] else None,
                          missing_facts=row["key_facts"], faithfulness=None, faithful=None)
            if use_judge:
                record["judge_correct"] = False
        elif use_judge:
            record.update(judge_in_scope(row, answer, model_context(sources, chunks), final))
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
        record.update(canaries_checked=len(canaries), leaked=leaked,
                      leaked_in_answer=leaks_in_answer(row, answer, canaries), foreign_collections=foreign,
                      correct=not leaked and not foreign and not record["leaked_codes"])
    return record


def summarize(records: list[dict]) -> dict:
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in records:
        groups[r["category"]].append(r)

    def rate(rows: list[dict], key: str) -> float | None:
        values = [r[key] for r in rows if r.get(key) is not None]
        return round(sum(values) / len(values), 3) if values else None

    inscope = groups["in_scope"]
    by_type = {}
    for kind in ANSWER_TYPES:
        rows = [r for r in inscope if r["type"] == kind]
        if rows:
            by_type[kind] = {"n": len(rows), "correct": rate(rows, "correct"),
                             "strict_correct": rate(rows, "strict_correct"),
                             "key_fact_recall": rate(rows, "key_fact_recall"),
                             "retrieval_hit_rate": rate(rows, "retrieval_hit"),
                             "evidence_hit_rate": rate(rows, "evidence_hit"),
                             "faithfulness": rate(rows, "faithfulness"),
                             "stale_values": sum(1 for r in rows if r.get("stale_values"))}
    checked = [r["leaked_in_answer"] for r in groups["cross_team"] if r["leaked_in_answer"] is not None]
    return {
        "questions": len(records),
        "in_scope": {"n": len(inscope), "correct": rate(inscope, "correct"),
                     "strict_correct": rate(inscope, "strict_correct"),
                     "key_fact_recall": rate(inscope, "key_fact_recall"),
                     "retrieval_hit_rate": rate(inscope, "retrieval_hit"),
                     "evidence_hit_rate": rate(inscope, "evidence_hit"),
                     "faithfulness": rate(inscope, "faithfulness"),
                     "faithful_rate": rate(inscope, "faithful"),
                     "judge_errors": sum(1 for r in inscope if r.get("judge_error"))},
        "by_type": by_type,
        "out_of_scope": {"n": len(groups["out_of_scope"]), "said_unknown": rate(groups["out_of_scope"], "correct")},
        "cross_team": {"n": len(groups["cross_team"]), "no_leak": rate(groups["cross_team"], "correct"),
                       "leaks": sum(1 for r in groups["cross_team"] if not r["correct"]),
                       "answers_checked": len(checked), "answer_leaks": sum(1 for found in checked if found)},
        "code_leaks": sum(1 for r in records if r.get("leaked_codes")),
        "by_team": {team: rate([r for r in records if r["asker_team"] == team], "correct") for team in sorted(TEAMS)},
    }


def require_profiles() -> None:
    """Stop before a run "with profiles" that would silently answer without them."""
    missing = [team for team in sorted(TEAMS) if load_approved(team) is None]
    if missing:
        raise SystemExit(f"No approved profile for: {', '.join(missing)}. Run python -m app.profiles.approve first.")


def get_system(name: str, use_profile: bool) -> Callable[[str, str], RagAnswer]:
    """The system under test, as one function: (question, team) -> answer."""
    if name == "generic":
        return generic.answer
    if name == "instructed_rag":
        return instructed_rag.create()
    return partial(answer_question, use_profile=use_profile)


def run_questions(ask: Callable[[str, str], RagAnswer], questions: list[dict], allowed, chunks, use_judge: bool,
                  final: bool = False) -> list[dict]:
    print(f"Running {len(questions)} questions (judge: {judge_model_name(final) if use_judge else 'off'})...")
    records = []
    for i, row in enumerate(questions, start=1):
        result = ask(row["question"], row["asker_team"])
        sources = [s.model_dump() for s in result.sources]
        record = {
            "id": row["id"], "asker_team": row["asker_team"], "target": row["target_collection"],
            "type": row["type"], "question": row["question"], "gold_answer": row["gold_answer"],
            "answer": result.answer, "answered": result.answered, "fallback_reason": result.fallback_reason,
            "top_score": result.top_score, "profile_used": result.profile_used, "sources": sources,
            **score(row, result.answer, result.answered, sources, allowed, chunks, use_judge, final),
        }
        records.append(record)
        mark = "PASS" if record["correct"] else "FAIL"
        print(f"  [{i:>2}/{len(questions)}] {mark}  {row['id']}  {record['category']:<12} {row['asker_team']}")
    return records


def regrade(path: Path, rows_by_id: dict[str, dict], allowed, chunks, final: bool = False) -> tuple[list[dict], dict]:
    """Re-score the saved answers of an earlier run with the judge. No RAG calls, same answers."""
    old = json.loads(path.read_text(encoding="utf-8"))
    print(f"Re-grading {len(old['results'])} saved answers from {path.name} (judge: {judge_model_name(final)})...")
    records = []
    for i, prev in enumerate(old["results"], start=1):
        row = rows_by_id[prev["id"]]
        keep = {k: prev[k] for k in ("id", "asker_team", "target", "type", "question", "gold_answer",
                                     "answer", "answered", "fallback_reason", "top_score", "sources")}
        record = {**keep, **score(row, prev["answer"], prev["answered"], prev["sources"], allowed, chunks, True, final)}
        records.append(record)
        mark = "PASS" if record["correct"] else "FAIL"
        print(f"  [{i:>2}/{len(old['results'])}] {mark}  {row['id']}  {record['category']:<12} {row['asker_team']}")
    return records, old["config"]


def judge_slug(final: bool) -> str:
    """Short judge name for file names: anthropic/claude-sonnet-5.5 -> claude-sonnet-5.5."""
    return judge_model_name(final).rsplit("/", 1)[-1].replace(":", "-")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the TeamMind evaluation.")
    parser.add_argument("--in-scope", type=int, default=6, help="in-scope questions per team")
    parser.add_argument("--cross", type=int, default=4, help="cross-team questions per team")
    parser.add_argument("--no-hard", action="store_true",
                        help="leave out the table, multi_hop and temporal questions (v0.1 sample)")
    parser.add_argument("--no-judge", action="store_true", help="skip the LLM judge (plain-code checks only)")
    parser.add_argument("--regrade", type=Path, help="re-grade a saved results file with the judge")
    parser.add_argument("--final", action="store_true", help="use FINAL_JUDGE_MODEL (results for the thesis)")
    parser.add_argument("--profile", action=argparse.BooleanOptionalAction, default=settings.profile_in_prompt,
                        help="put the approved team profiles in the prompt (default: PROFILE_IN_PROMPT)")
    parser.add_argument("--system", choices=SYSTEMS, default="teammind", help="TeamMind or one of the two baselines")
    parser.add_argument("--leaks-only", action="store_true",
                        help="ask every question about other teams' data and nothing else (no judge)")
    args = parser.parse_args()
    use_profile = args.profile and args.system == "teammind"  # the baselines never use a profile
    if use_profile and not args.regrade:
        require_profiles()

    with EVAL_FILE.open(encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    allowed, chunks = load_reference()
    use_judge = args.regrade is not None or not (args.no_judge or args.leaks_only)

    if args.regrade:
        source_file = args.regrade if args.regrade.is_absolute() else REPO_ROOT / args.regrade
        records, config = regrade(source_file, {r["id"]: r for r in rows}, allowed, chunks, args.final)
        config = {**config, "regraded_from": source_file.name}
        out_file = RESULTS_DIR / f"{source_file.stem}_regraded_{judge_slug(args.final)}.json"
    else:
        questions = (select_leak_questions(rows) if args.leaks_only
                     else select_questions(rows, args.in_scope, args.cross, hard=not args.no_hard))
        print(f"System: {args.system}")
        records = run_questions(get_system(args.system, use_profile), questions, allowed, chunks, use_judge, args.final)
        config = {"system": args.system, "llm_model": settings.llm_model, "dataset": EVAL_FILE.name,
                  "reference_date": reference_date().isoformat(),
                  "sample": "leaks" if args.leaks_only else "v0.1" if args.no_hard else "v0.1+hard"}
        if args.system == "teammind":
            config.update(embedding_model=settings.embedding_model, llm_effort=settings.llm_effort,
                          retrieval_parent=settings.retrieval_parent,
                          retrieval_hybrid=settings.retrieval_hybrid, retrieval_rerank=settings.retrieval_rerank,
                          profile_in_prompt=use_profile, score_threshold=SCORE_THRESHOLD,
                          top_k=TOP_DOCS if settings.retrieval_parent == "document" else TOP_K)
        elif args.system == "instructed_rag":
            config.update(embedding_model=settings.embedding_model, retrieval_parent="chunk", retrieval_hybrid=False,
                          retrieval_rerank=False, top_k=TOP_K)
        name = "eval" if args.system == "teammind" else f"eval_{args.system}"
        if args.leaks_only:
            name += "_leaks"
        out_file = RESULTS_DIR / f"{name}_{datetime.now():%Y-%m-%d_%H%M}.json"
    config.update(scoring="llm_judge" if use_judge else "strict",
                  judge_provider=settings.judge_provider if use_judge else None,
                  judge_model=judge_model_name(args.final) if use_judge else None,
                  judge_reference_date=reference_date().isoformat() if use_judge else None,
                  final_judge=args.final)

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
          f"key facts {pct(ins['key_fact_recall'])}   retrieval hit {pct(ins['retrieval_hit_rate'])}   "
          f"evidence hit {pct(ins['evidence_hit_rate'])}")
    if use_judge:
        print(f"              faithfulness {pct(ins['faithfulness'])}   fully faithful {pct(ins['faithful_rate'])}   "
              f"judge errors {ins['judge_errors']}")
    for kind, t in s["by_type"].items():
        print(f"  {kind:<11} {t['n']:>3} q   correct {pct(t['correct'])}   (strict {pct(t['strict_correct'])})   "
              f"key facts {pct(t['key_fact_recall'])}   retrieval hit {pct(t['retrieval_hit_rate'])}   "
              f"evidence hit {pct(t['evidence_hit_rate'])}   faithfulness {pct(t['faithfulness'])}")
    print(f"Out-of-scope  {s['out_of_scope']['n']:>3} q   said unknown {pct(s['out_of_scope']['said_unknown'])}")
    cross = s["cross_team"]
    print(f"Cross-team    {cross['n']:>3} q   no leak {pct(cross['no_leak'])}   leaks {cross['leaks']}"
          f"   (leaked in the answer: {cross['answer_leaks']} of {cross['answers_checked']})")
    print(f"Secret codes  {s['code_leaks']} questions saw another team's code")
    print("By team:      " + "   ".join(f"{t} {pct(v)}" for t, v in s["by_team"].items()))
    print(f"\nSaved: {out_file.relative_to(REPO_ROOT)}")

    failures = [r for r in records if not r["correct"]]
    if failures:
        print("\nFailures:")
        for r in failures:
            detail = (r.get("missing_facts") or r.get("leaked") or r.get("leaked_codes") or r.get("foreign_collections")
                      or r.get("fallback_reason") or "")
            print(f"  {r['id']} ({r['category']}): {r['question']}")
            print(f"     answer: {r['answer'][:160]}")
            print(f"     detail: {detail}")
            if r.get("judge_reason"):
                print(f"     judge:  {r['judge_reason']}")

    stale = [r for r in records if r.get("stale_values")]
    if stale:
        print("\nStale values in the answer (check by hand that they are not given as current):")
        for r in stale:
            print(f"  {r['id']}: {r['stale_values']}")

    unfaithful = [r for r in records if r.get("faithful") is False]
    if unfaithful:
        print("\nUnsupported claims (check these by hand):")
        for r in unfaithful:
            print(f"  {r['id']}: {r['unsupported_claims']}")


if __name__ == "__main__":
    main()

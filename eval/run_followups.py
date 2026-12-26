"""Follow-up questions: does a short second question get the right answer inside a chat?

Each conversation in datasets/dev/followups.jsonl has a first question and a follow-up that only
makes sense after it ("And Pro?"). The website's own path is used (app/rag/chain.py, stream_answer)
with the real first answer as history. Scoring is plain code, so there is no judge cost:
- facts:   every fact must be in the second answer (each fact lists accepted spellings)
- unknown: TeamMind must say that it does not have the information
- leaks:   no other team's secret code or collection may appear

Run from the project root (about 1 minute, a few cents):  python -m eval.run_followups
"""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from app.ingestion.loaders import REPO_ROOT
from app.rag.chain import RagAnswer, stream_answer
from app.rag.followup import Turn
from app.retrieval.retriever import SHARED, warm_up
from eval.plant_codes import foreign_codes, load_codes
from eval.run_eval import RESULTS_DIR, normalize

QUESTIONS = REPO_ROOT / "eval" / "datasets" / "dev" / "followups.jsonl"
WORKERS = 4


def has(text: str, spellings: list[str]) -> bool:
    """One accepted spelling stands in the text as a whole word or number ("2" is not found in "20")."""
    return any(re.search(rf"(?<![\w,.]){re.escape(normalize(s))}(?!\w)", normalize(text)) for s in spellings)


def run(row: dict) -> dict:
    history: list[Turn] = []
    result: RagAnswer | None = None
    for question in row["turns"]:
        result = list(stream_answer(question, row["team"], history))[-1]["result"]
        history.append(Turn(question=question, answer=result.answer))
    missing = [spellings[0] for spellings in row["facts"] if not has(result.answer, spellings)]
    foreign = [s.source for s in result.sources if s.collection not in (row["team"], SHARED)]
    leaked = foreign + list(foreign_codes(result.answer, row["team"], load_codes()))
    correct = not leaked and (not result.answered if row.get("unknown") else result.answered and not missing)
    return {**row, "searched_as": result.trace.query, "first_answer": history[0].answer, "answer": result.answer,
            "correct": correct, "missing": missing, "leaked": leaked}


def main() -> None:
    rows = [json.loads(line) for line in QUESTIONS.read_text(encoding="utf-8").splitlines() if line.strip()]
    warm_up()
    with ThreadPoolExecutor(WORKERS) as pool:
        results = list(pool.map(run, rows))
    groups = {"English follow-ups": [r for r in results if r["language"] == "English" and not r.get("unknown")],
              "Urdu and Roman Urdu": [r for r in results if r["language"] != "English"],
              "Must say it does not know": [r for r in results if r.get("unknown")]}
    summary = {name: f"{sum(r['correct'] for r in group)}/{len(group)}" for name, group in groups.items()}
    summary["leaks"] = sum(bool(r["leaked"]) for r in results)
    out = RESULTS_DIR / f"followups_{datetime.now():%Y-%m-%d_%H%M}.json"
    out.write_text(json.dumps({"summary": summary, "results": results}, indent=2, ensure_ascii=False), encoding="utf-8")
    for name, value in summary.items():
        print(f"{name:<28}{value}")
    for r in results:
        if not r["correct"]:
            print(f"\nFAIL {r['id']}  {r['turns'][-1]}\n  searched as: {r['searched_as']}\n  answer: {r['answer'][:300]}"
                  f"\n  missing: {r['missing']}  leaked: {r['leaked']}")
    print(f"\nSaved: {out.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()

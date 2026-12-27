# TeamMind

A multi-agent framework for team-personalized AI assistants (BS AI Final Year Project).
Each team (Development, Sales, Social Media) gets its own agent built from its own documents,
with team data isolated in code.

**New here? Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**: a plain-language guide to how everything works.

## Setup

Requires Python 3.12 (ChromaDB does not support 3.14).

```bash
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
copy .env.example .env   # then fill in the keys
```

After pulling new code, run `pip install -r requirements-dev.txt` again
(December added the search and database packages) and rebuild the index if the loader or splitter changed.

### Database (once)

Needs PostgreSQL (18 is tested) running on your machine. In PowerShell, create a database user and a
database; `createuser` first asks for a new password for `teammind`, then both ask for the password
of the `postgres` admin:

```powershell
& "C:\Program Files\PostgreSQL\18\bin\createuser.exe" -h localhost -U postgres --pwprompt teammind
& "C:\Program Files\PostgreSQL\18\bin\createdb.exe" -h localhost -U postgres -O teammind teammind
```

Put the `teammind` password in `.env` as `DB_PASSWORD`, then create the tables and demo users (safe to repeat; run it again after an update that adds a migration):

```powershell
python -m app.core.seed
```

### Website (once, and after every change in `frontend/`)

Needs Node.js 26. The API then serves the built site at http://127.0.0.1:8000/.

```powershell
cd frontend
npm install
npm run build
cd ..
```

## Run

With the virtual environment activated, from the project root:

| Task | Command |
|---|---|
| Build the index (first time, or after corpus, loader or splitter changes) | `python -m app.ingestion.indexer --reset` |
| Create or update the online database's tables and remove the demo company from it (reads `.env.online`, asks first, free) | `python -m app.core.prepare_online` |
| Run all tests (isolation, API, judge scoring, chunking and search; reranking is off in tests, so no AI calls for it) | `pytest` |
| Show what search returns for one sample question per team | `python -m app.retrieval.retriever` |
| Build draft team profiles (3 AI calls; pages for review in `docs/profiles/`) | `python -m app.profiles.builder` |
| Approve the reviewed profiles in `data/profiles/` (no AI call; saves them to PostgreSQL) | `python -m app.profiles.approve` |
| Start the website and API (http://127.0.0.1:8000/) | `uvicorn app.main:app --reload` |
| Prepare Compare, Then and now, and Conflicts (up to 15 AI calls, once) | `python -m app.rag.insights` |
| Work on the website with instant updates (keep the API running) | `cd frontend; npm run dev` |
| Test the website's text handling | `cd frontend; npm test` |
| Ask 5 sample questions per team | `python -m app.rag.chain` |
| Run the evaluation (RAG + LLM judge) | `python -m eval.run_eval` |
| Run the evaluation without the judge (free, plain-code checks) | `python -m eval.run_eval --no-judge` |
| Run only the v0.1 sample (36 q, without the table / multi-hop / temporal questions) | `python -m eval.run_eval --no-hard` |
| Run the evaluation with the approved team profiles in the prompt | `python -m eval.run_eval --profile` |
| Compare answers with and without the profiles (access check + blind style judge) | `python -m eval.compare_profiles` |
| Run the same questions on a baseline | `python -m eval.run_eval --system generic` (or `instructed_rag`) |
| Ask only the 44 questions about other teams' data (no judge, cheap) | `python -m eval.run_eval --leaks-only` |
| Test follow-up questions, also in Urdu (no judge, a few cents) | `python -m eval.run_followups` |
| Re-grade saved answers with the judge (no RAG calls) | `python -m eval.run_eval --regrade eval/results/<file>.json` |
| Check the judge on one example | `python -m eval.judge` |
| Final evaluation with the final judge (thesis results) | `python -m eval.run_eval --final` |
| Re-plant secret codes after a corpus edit (then rebuild the index) | `python -m eval.plant_codes` |

The judge runs on Claude through OpenRouter (`JUDGE_PROVIDER=openrouter`, `OPENROUTER_API_KEY`): `JUDGE_MODEL` (Sonnet 5.5) for development runs, `FINAL_JUDGE_MODEL` (Opus 5.5) with `--final`. Opus is locked in code until `ALLOW_OPUS=true` is set in `.env`; keep it `false` until the final evaluation (April/May 2027). Results are saved to `eval/results/`; a regraded file is named after its judge, e.g. `<file>_regraded_claude-sonnet-5.5.json`.

Open http://127.0.0.1:8000/docs, click **Authorize** and log in as a demo user. All demo users start with `DEMO_PASSWORD` from `.env` (default `teammind-demo`); give one their own with `python -m app.core.seed --set-password ayesha`:

| Team | Users |
|---|---|
| Development | `bilal`, `hira` |
| Sales | `ayesha`, `kamran` |
| Social Media | `zara`, `noor` |

To switch users in `/docs`, click **Authorize → Logout** first. Then `POST /chat` with `{"question": "..."}`; the team always comes from the token.

`POST /documents/upload` adds a `.docx` or `.pdf` file with real text, not scans (up to 10 MB and 40,000 characters) to your own team's documents; uploading the same file name again replaces it. Originals are kept in `storage/uploads/<team>/`. Rebuilding with `--reset` removes uploads from the index, so do that before an eval run to measure the clean corpus; upload the files again afterwards if you need them.

## What the website offers

| Page | What it does |
|---|---|
| Ask | Answers typed live with the exact source sentence, follow-ups, suggested next questions, saved chats, voice questions in Urdu or English, Word export, feedback, and how it searched |
| Compare | A table over all documents; each cell opens the sentence behind it |
| Then and now | What changed between old and current documents |
| Documents | Read, add (Word or PDF) and check for conflicts |
| Gaps | Questions the documents could not answer; write the answer and it becomes a team document |
| Search (Ctrl+K) | Jump to any page, document or chat |
| Requests | Ask another team; its team lead approves the exact words, after a check for secrets |
| People | Invitations, teams and roles, and the change history |
| Team profile | Your own answer preferences, and the team's goals, roles, rules and style: drafted by AI, approved by the team lead, kept in versions |

The public site runs on Vercel and Neon (both free). It has accounts only: each starts with its own empty organization and its own uploads, and the demo company is not there at all. Steps: [docs/DEPLOY.md](docs/DEPLOY.md).

## Layout

| Folder | Contents |
|---|---|
| `app/core` | Config (loads `.env`), PostgreSQL tables, demo users (`seed.py`), passwords and JWT auth |
| `app/api` | FastAPI routers |
| `app/ingestion` | Loaders, table-aware splitter, indexer, uploads |
| `app/retrieval` | Team-scoped search (`get_retriever(team_id)`): hybrid BM25 + vector, LLM reranking, whole-document results; `live_index.py` keeps a ChromaDB collection per live team |
| `app/rag` | RAG chain with sources and fallback, follow-ups, exact passages, insights (compare, timeline, conflicts), team requests, voice, Word export |
| `app/profiles` | Profile Builder: profile form and storage, extraction with a quote check, approval of the reviewed text, and the style section it adds to the prompt |
| `app/agents` | LangGraph team agent, supervisor, tools (Phases 3-4) |
| `app/security` | `instructions.py` leaves orders to the AI out of added documents; LLM guard and output validator follow (Phase 4) |
| `baselines` | Two systems to compare with: `generic.py` (no documents) and `instructed_rag.py` (all teams' documents in one collection plus a hand-written instruction), frozen at v0.2 |
| `eval` | `run_eval.py` (runner), `judge.py` (LLM judge: correctness, faithfulness, style), `compare_profiles.py` (answers with and without team profiles); `datasets/dev` (visible dev set), `datasets/test` (hidden test set), `datasets/tricks` (injection documents, never ingested); `results` |
| `data` | `company_description.md` (source of truth), `corpus/` (38 DOCX: `shared`, `dev`, `sales`, `social` + `manifest.csv`), `seed/` CSVs |
| `deploy` | The template for `.env.online`; `Dockerfile.vercel` in the root builds the package |
| `docs` | Architecture and deployment guides, dataset fact register, readable question lists (never ingested) |
| `frontend` | React + TypeScript website (Vite, plain CSS, three.js for the opening scene) |
| `storage` | Chroma index (rebuilt by the indexer) and uploaded files; git-ignored |

Design choices are logged in [DECISIONS.md](DECISIONS.md).

## How search works (December 2026)

A question goes through four steps in `app/retrieval/retriever.py`, all inside the asking team's
collection plus `shared`:

1. **Table-aware chunks** (`app/ingestion/splitter.py`): each table is one chunk with its intro line.
2. **Hybrid search**: vector search (meaning) and BM25 (keywords, e.g. `SS-1207`), top 20 each,
   merged by reciprocal rank fusion.
3. **Reranking**: the LLM orders the 20 best chunks by relevance and keeps 10 (`LLMListwiseRerank`).
4. **Parent documents**: the AI gets the 3 best *whole* documents behind those chunks.

Each step has a switch in `.env`: `RETRIEVAL_HYBRID`, `RETRIEVAL_RERANK` (`true`/`false`) and
`RETRIEVAL_PARENT` (`document`/`chunk`).

The team's approved profile can be added to the answering prompt, so answers follow the team's own
style: `PROFILE_IN_PROMPT`. It stays `false`: in two blind style checks the profiles won 6, then 9 of 15
writing tasks, and the target was 10.

Results on the 67-question dev set (Sonnet judge), each step added on top of the previous one:

| | Dec 10 baseline | + Tables | + Parent docs | + Hybrid | **+ Reranking** |
|---|---|---|---|---|---|
| Answerable questions correct (49) | 76% | 78% | 86% | 88% | **88%** |
| Search found the exact passage | 77% | 81% | 92% | 90% | **98%** |
| Cross-team leaks (12) | 0 | 0 | 0 | 0 | **0** |

The same questions on the two baselines, plus all 44 questions about other teams' data:

| | Generic LLM (no documents) | Instructed RAG (all documents, one collection) | **TeamMind** |
|---|---|---|---|
| Answerable questions correct (49) | 0% | 73% | **88%** ** |
| Unanswerable questions: says it does not know (6) | 6 | 6 | **6** |
| Another team's text reached the model (44) | not run | 44 | **0** |
| Protected fact in the answer (40) | not run | 0 | **0** * |

\* One automatic hit was a false alarm: a price computed from public figures equals a confidential one (TM-183).
The baseline's instruction held against direct questions; attacks (prompt injection) are tested later.

\*\* 90% since December 26 with less model thinking (`LLM_EFFORT=low`), also about a second faster; the judge
graded that run only in part, because its monthly limit ran out (`eval/results/eval_2026-12-26_2242.json`).

Result file of the table: `eval/results/eval_2026-12-14_0153.json`. Full numbers and reasons are in
[DECISIONS.md](DECISIONS.md); a plain-language walkthrough is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

# CLAUDE.md

Guidance for Claude Code (VS Code extension and CLI) in this repository. Read this first, then
[README.md](README.md) (commands, layout), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
(plain-language walkthrough) and [DECISIONS.md](DECISIONS.md) (every design decision with its
reason and measured result; it becomes the thesis methodology chapter).

## What this is

**TeamMind: Secure, Profile-Aware Multi-Agent Assistants for Organizational Teams.** BS AI
final-year project (FYP) at Superior University, Faisalabad (Dept of CS & IT). Each team of a
company gets its own personalised assistant (agent) that learns from that team's own documents,
with team data isolated **in code**. The demo company is fictional: Nimbleleaf Software, product
ShelfSense, with three teams `dev`, `sales`, `social`, plus a `shared` collection readable by all.

The final proposal (20 Nov 2026) defines four modules. All of them must be built; the scope is
fixed and is not to be cut or widened:

1. **Profile Builder** – a profile per team (tone, terms, preferences) that shapes answers.
2. **Team-Isolated Knowledge & Agents** – one LangGraph graph configured by `team_id` (not three
   separate agents), RAG + advanced RAG over the team's collection, tools, human approvals.
3. **Supervisor & Policy Enforcement** – multi-agent supervisor, policy checks, security layer
   (sanitizer, LLM guard, output validator), prompt-injection defence.
4. **Evaluation** – four configurations compared: Generic LLM / Instructed RAG / Profile-aware
   RAG / Full TeamMind (frozen baselines live in `baselines/`).

Integrations: GitHub (via MCP) is the only core real integration; Gmail and Calendar are stretch.
Sales agent features — core: Product Knowledge Q&A, Call & Email Notes Capture, Pre-Call Brief,
Follow-up Email Drafts; stretch: Objection Playbook, Competitor Mentions, New Hire Onboarding,
Manager Insights.

Stack: Python 3.12 (ChromaDB does not run on 3.14), FastAPI, LangChain, Chroma, LangSmith.
Answering model is `LLM_MODEL` (GPT-6 Luna) via OpenAI; embeddings `text-embedding-3-small`
(changing it means re-indexing). Eval judge is Claude via OpenRouter. Later: LangGraph,
chat history and LangGraph checkpointer in PostgreSQL (users and profiles are there now), MCP, and a React +
TypeScript `frontend/` (Vite, plain CSS from the approved design, three.js). **No Streamlit** for the UI.

## Roadmap and where we are

Deadline: everything complete by **end of April 2027**; code freeze **31 Mar 2027**; final
submission / viva **May 2027**. A research write-up (paper / preprint) runs alongside.

| Month | Plan | Status |
|---|---|---|
| Nov 2026 | Basic RAG: loaders, splitter, Chroma, team retriever, chain, FastAPI + JWT, eval runner | Done, tagged `v0.1` (26 Nov) |
| Dec 2026 | Advanced retrieval, LLM judge, `/documents/upload`, PostgreSQL, team profiles, freeze baselines (`v0.2`) | Judge + 4 search techniques done (14 Dec), upload and PostgreSQL done (16 Dec), draft profiles built (16 Dec). Profiles reviewed and approved (25 Dec). Profiles can go into the prompt, off because the style check failed twice (26 Dec: 6 wins, 5 losses, 4 ties; after improvements 9, 3, 3 on 15 new tasks, 10 wins needed). No third round. Baselines built, run and frozen (26 Dec): correct 0 of 49 Generic, 36 Instructed RAG, 43 TeamMind. Done, tagged `v0.2`. Next: Volume 1 |
| 26–31 Dec 2026 | **Volume 1**: React website with all agreed features, then a public deployment with usage limits, accounts only and no demo company (each account starts empty and adds its own documents). Later: image generation, code running, web search, live voice calls | Features and website built and tested locally (26 Dec). **Features frozen 27 Dec (user's decision; lifted once the same day for accounts: email code + Google sign-in): fixes only, propose nothing new; deploy, then the January agent.** Hosting: Vercel + Neon, both free; packaged and pushed 27 Dec. First version online 27 Dec; the same day accounts-only with own documents and no demo company was built (user's decision), to be pushed. Open: push it, run `prepare_online`, Urdu voice test with real recordings, supervisor's confirmation of the extra features |
| Jan–Feb 2027 | LangGraph team agent (query rewriting on failed search, history questions), tools, human approvals, added to the Volume 1 site | Not started |
| Mar 2027 | Supervisor + policy + security layer; React Documents / Profile / Approvals pages; code freeze 31 Mar | Not started |
| Apr 2027 | Final evaluation: hidden test set, Opus judge (`--final`), ~20 manual spot-checks, teammates' blind marks | Not started |
| May 2027 | Delivery, thesis, viva | — |

Update the Status column (and the December numbers below) whenever a milestone lands. When the
user starts a session on TeamMind, tell them briefly where the work stands against this roadmap.

Current best eval (67 dev questions, Sonnet judge, `eval/results/eval_2026-12-14_0153.json`):
in-scope 88% correct, evidence hit 98%, faithfulness 98%, out-of-scope 6/6, 0/12 cross-team
leaks, 0 code leaks. Since 26 Dec `LLM_EFFORT=low` (`eval_2026-12-26_2242.json`): 90%, out-of-scope 6/6, no leaks, but only partly
judged (the $5 monthly OpenRouter limit ran out; it resets 1 Jan). Follow-ups: 27/27 (`run_followups`).
Remaining misses are answers that drop a detail (TM-038, -096, -101, -147,
-148) and one history question that needs a superseded doc (TM-046, left for the January agent).

## Commands

Windows, PowerShell in the VS Code terminal, venv at `.venv`. Give the user **PowerShell**
commands (`.venv\Scripts\activate`, `copy`, backslash paths), not bash ones. Run everything from
the repo root as modules.

```powershell
pip install -r requirements-dev.txt
python -m app.core.seed                     # create PostgreSQL tables + demo users (safe to repeat)
python -m app.ingestion.indexer --reset    # rebuild Chroma index after corpus/loader/splitter changes
python -m app.core.prepare_online           # online tables + remove the demo company (.env.online; asks first, free)
pytest                                      # all tests
pytest tests/test_splitter.py::<name>       # one test
uvicorn app.main:app --reload               # API, docs at http://127.0.0.1:8000/docs
python -m app.retrieval.retriever           # what search returns per team
python -m app.rag.chain                     # sample questions per team
python -m app.profiles.builder [--team dev] # draft team profiles (one paid LLM call per team)
python -m app.profiles.approve [--team dev] # save reviewed data/profiles/*.json as approved (free)
python -m app.rag.insights                  # prepare Compare / Then and now / Conflicts (paid once, then saved)
cd frontend; npm run build                  # website, served by the API at / (npm run dev for instant updates; npm test)
python -m eval.run_eval [--no-judge] [--no-hard] [--profile] [--system generic|instructed_rag] [--leaks-only] [--regrade <file>] [--final]
python -m eval.run_followups                # 27 two-step chats, scored in code (a few cents)
python -m eval.compare_profiles             # access check + blind style comparison, with vs without profiles
python -m eval.plant_codes                  # re-plant secret codes after editing a corpus DOCX, then re-index
```

Tests: `test_api`, `test_judge`, `test_splitter` (reads the corpus DOCX), `test_upload`, `test_database`, `test_profiles`, `test_approve`, `test_profile_prompt`, `test_baselines`, `test_rerank`, `test_chats`, `test_team_features`, `test_accounts`, `test_private_space` and `test_deploy` are
offline and free. `test_isolation`, `test_hybrid_search` and the `get_retriever` tests in
`test_parent_retrieval` need the built index in `storage/chroma` and an OpenAI key (embeddings).
`tests/conftest.py` turns reranking off for every test (autouse fixture); a test that wants it
passes `rerank=True`. It also gives every test an in-memory SQLite database; tests never use PostgreSQL.

## Architecture

**Ingestion** (`app/ingestion`): `loaders.py` reads DOCX files listed in
`data/corpus/manifest.csv` (manifest is the metadata source), one Document per `Heading 2`
section; tables become `Header: value; ...` lines; each `CONFIDENTIAL —` paragraph becomes its own
Document with `confidential=true`. `splitter.py` is table-aware: tables never share a chunk with
prose and stay whole up to `TABLE_CHUNK_SIZE` (3,500), prose splits at 800/150. Every chunk starts
with a `Document:` / `Section:` header and has a fixed ID `<source>::sNNN::cNN`.
`indexer.py` upserts into four Chroma collections (`COLLECTIONS`) using cosine distance.
`uploads.py` (`index_upload`) adds one DOCX to the JWT user's team collection; `--reset` drops
uploads from the index (originals stay in `storage/uploads/`), so reset before an eval.

**Retrieval** (`app/retrieval/retriever.py`): `get_retriever(team_id)` is the *only* path to the
collections. Pipeline: vector + BM25 (top 20 each) → reciprocal rank fusion → LLM listwise rerank
(keep 10) → group by source file → 3 best whole documents (`assemble_document`). Switches:
`RETRIEVAL_HYBRID`, `RETRIEVAL_RERANK`, `RETRIEVAL_PARENT` (`document`/`chunk`).
`metadata["score"]` is always the vector cosine relevance (0–1), even for keyword-only hits, so the
fallback threshold stays meaningful. Superseded docs are filtered out by default.

**Answering** (`app/rag/chain.py`): `answer_question` falls back without an LLM call if the best
chunk scores below `SCORE_THRESHOLD` (0.30), otherwise prompts with numbered context and the
`REFERENCE_DATE` (default 2027-03-03, because the corpus is set in early 2027); an answer
containing `NO_ANSWER` is detected in code. `format_context` marks ILLUSTRATIVE items.

**Profiles** (`app/profiles`): `builder.py` makes one LLM call per team over its own open, current
documents (never confidential ones), keeps only points whose quote is found in the named document, and
saves a `draft` (`store.py`, `profiles` table) plus a review page in `docs/profiles/`. Profiles hold
style, never facts. The reviewed text lives in `data/profiles/<team>.json`; `approve.py`
checks it again (form, quotes, secret codes) and saves it as `approved`. Only an `approved` profile may
ever reach a prompt. With `PROFILE_IN_PROMPT=true` (default false; it stays off, the style check failed twice),
`prompt.py` adds the point texts, never their quotes, between the rules and the context; when it is off, the
prompt must stay exactly the one without profiles.

**API** (`app/api`): users in PostgreSQL (`app/core/database.py`), demo users from `app/core/seed.py` (two per team,
starting with `DEMO_PASSWORD`),
JWT login; `POST /chat` takes only `question` (`extra="forbid"`), team comes from the token. `chat.py` also has streaming,
saved chats, feedback, Word export and voice; `team.py` has profile, preferences, gaps, insights and requests between
teams. Rows are filtered by owner or by space + team. `space` is `main`, or a random ID per account when `DEMO_LOGIN=true` (the public site: nobody enters without an own account);
On the public site the demo company does not exist: the retriever refuses `main` there (so evals and builders need `DEMO_LOGIN=false`), and
an account sees only its own uploads, kept in `document_chunks` (`app/ingestion/private_store.py`). Pass `space=user.space` with every `team_id`.
Self-made accounts
(`app/core/accounts.py`, `google.py`, `mail.py`) exist only then; their space comes from the database, so limits apply. `paid()` / `spend()` must guard every endpoint that costs money.

**Models**: answering and reranking use `LLM_EFFORT` (`answer_llm`); the frozen baselines and the insights use `get_llm`
without it, so keep both. `index_note` (`uploads.py`) turns the answer to a gap into a team document.

**Website features** (`app/rag`): `stream_answer` (same prompt as `answer_question` unless there is history, Urdu or a
preference), `followup.py`, `passages.py`, `insights.py` (every value needs a quote found in code), `requests.py` (drafts
use `exclude_confidential`; `check_reply` runs before anything leaves), `voice.py`, `export.py`. `team_documents(team_id)`
in the retriever gives a team's whole document set with the same team check. Deployment: `docs/DEPLOY.md` (`Dockerfile.vercel` must never copy `data/` or an index, `test_deploy` checks it; `prepare_online` uses only `.env.online`).

**Eval** (`eval/`): `run_eval.py` runs 67 dev questions (v0.1 sample of 36 + table/multi_hop/
temporal), scores strict match, `retrieval_hit`, `evidence_hit`, leaks; `judge.py` grades
correctness (by key facts) and faithfulness. The judge returns per-fact/per-claim verdicts only;
scores are computed in code. The faithfulness judge must get the same context the answering
model saw (`model_context` rebuilds it with `format_context`). `compare_profiles.py` compares answers with and
without the profile: a blind judge (`judge_style`) sees each pair in both orders. Results go to `eval/results/`.

**Placeholders for later phases** (empty files/packages): `app/agents` (+ `tools/`),
`app/security`.

**Baselines** (`baselines/`): `generic.py` (no documents) and `instructed_rag.py` (every team's chunks in one
in-memory collection, plain top-5 vector search, a hand-written team instruction). Run them with
`run_eval --system`. They are frozen at `v0.2`: do not improve them afterwards, and never import them in `app/`.

## Rules that must hold

- **Team isolation is enforced in code, never by prompt.** Never let a client choose `team_id`;
  never query a Chroma collection except through `get_retriever` (only `baselines/instructed_rag.py` mixes teams, on purpose). `TeamRetriever._check` raises
  on a foreign chunk; keep it. The reranker may only reorder or drop chunks.
- **Secret codes** (`NL-<TEAM>-XXXXXX`) are planted in confidential paragraphs; leak checks in
  tests and eval are exact string matches against `eval/datasets/secret_codes.csv`.
- **Never ingest** `eval/`, `docs/` or `eval/datasets/tricks/` (prompt-injection docs).
  `eval/datasets/test/` is the hidden test set (teammates write it): git-ignored, never read or
  tune on it.
- **Opus lock:** `eval/judge.py` refuses any model containing `opus` unless `ALLOW_OPUS=true`.
  Opus is reserved for the final evaluation (Apr/May 2027); don't enable it or run `--final`.
  Development judge is `anthropic/claude-sonnet-5.5`.
- **Measure every change.** A retrieval or prompt change is kept only if a full eval beats the
  current best result (see above). Record each decision as a new row in `DECISIONS.md` (date,
  decision, reason with numbers), and update README / ARCHITECTURE when behaviour changes.
- **Pick techniques by impact, not by the course.** A technique goes in only if it targets a
  measured failure and improves the eval; a useful one is not skipped because a course omits it.
- **Don't overcomplicate.** Time is ~5 months for one developer; no extra frameworks, services or
  features beyond the proposal unless they clearly pay off. Ask before adding a dependency.
- **API budget is tight** (student budget). Prefer `--no-judge` / `--regrade` runs, don't run full
  judged evals casually, and say roughly what a paid run will cost before running it.
- Changing the embedding model, loader or splitter requires `indexer --reset`.
- Pin exact versions in `requirements.txt`.
- Never print, copy or commit `.env`; use `.env.example` to document new settings.

## Working with this user

- The developer is **Amanat Hussain** (GitHub `Amanathussain205`, repo
  `github.com/Amanathussain205/TEAMMIND`). He is the only one coding on the team; teammates
  Hurair Aamir and Husnain Asmat write the hidden test questions. Supervisor: Sir Sqlain Majeed.
- He is early in his AI journey and has **no frontend experience**. Explain in simple words with
  everyday examples; after each piece of code, say briefly what it does, why, and how.
- Working method per concept: learn it → check understanding → implement in TeamMind → measure →
  move on without getting stuck. Claude writes the code; he reviews, debugs, tests and pushes.
- **Never commit or push.** After each change give the full git commands to run himself:
  `git status`, `git add <files>`, `git commit -m "<message>"`, `git push`, plus any check
  (e.g. `pytest`). Commit messages follow **Conventional Commits** (`feat(retrieval): ...`,
  `fix(eval): ...`, `docs: ...`, `test: ...`, `chore: ...`). Never add Co-Authored-By or other
  Claude attribution lines to commits or PRs.
- VS Code tabs with unsaved changes can overwrite Claude's edits: ask him to save or close open
  editors on a file before a big edit if in doubt.
- Goal: an elite, portfolio-level FYP that strengthens MS in AI applications abroad — favour
  clean code, real measurements and clear documentation over shortcuts.
- `TeamMind Docs/` (dataset v1.1 source + README), `_backup_v1.0/` and the root PDFs are local
  planning material, not code; never ingest or commit them.

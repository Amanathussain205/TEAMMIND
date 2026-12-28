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

**Order of the planning documents** (Amanat's rule): 1) the FYP proposal (20 Nov 2026, submitted) always has the final word;
2) the roadmap shows the path, where it does not contradict the proposal or a newer decision; 3) the monthly task plan only helps
with dates and numbers. An idea beyond them, also a very good one, is shown to Amanat first and built only after a yes.

The proposal defines four modules. All of them must be built; the scope is fixed and is not to be cut or widened:

1. **Profile Builder** – a versioned profile per team (goals, roles, responsibilities, methods, policies, style), drafted by AI,
   reviewed by the team lead, that shapes answers.
2. **Team-Isolated Knowledge & Agents** – one LangGraph graph configured by `team_id` (not three
   separate agents), RAG + advanced RAG over the team's collection, tools, human approvals.
3. **Supervisor & Policy Enforcement** – multi-agent supervisor, backend checks, audit log, security layer
   (sanitizer, LLM guard, output validator), prompt-injection defence.
4. **Evaluation** – four configurations compared: Generic LLM / Instructed RAG / Profile-aware
   RAG / Full TeamMind (frozen baselines live in `baselines/`).

Integrations: GitHub (via MCP) is the only core real integration; Gmail and Calendar are stretch.
Sales agent features — core: Product Knowledge Q&A, Call & Email Notes Capture, Pre-Call Brief,
Follow-up Email Drafts; stretch: Objection Playbook, Competitor Mentions, New Hire Onboarding,
Manager Insights.

Stack: Python 3.12 (ChromaDB does not run on 3.14), FastAPI, LangChain, Chroma, LangSmith.
Answering model is `LLM_MODEL` (GPT-6 Luna) via OpenAI; embeddings `text-embedding-3-small`
(changing it means re-indexing). Eval judge is Claude via OpenRouter. PostgreSQL (SQLAlchemy, Alembic) holds accounts, chats,
profiles and the audit log. Website: React + TypeScript in `frontend/` (Vite, plain CSS from the approved design, three.js);
**no Streamlit**. Later: LangGraph with its checkpointer in PostgreSQL, and MCP.

## Roadmap and where we are

Deadline: everything complete by **end of April 2027**; code freeze **31 Mar 2027**; final
submission / viva **May 2027**. A research write-up (paper / preprint) runs alongside.

| Month | Plan | Status |
|---|---|---|
| Nov 2026 | Basic RAG: loaders, splitter, Chroma, team retriever, chain, FastAPI + JWT, eval runner | Done, tagged `v0.1` (26 Nov) |
| Dec 2026 | Advanced retrieval, LLM judge, `/documents/upload`, PostgreSQL, team profiles, freeze baselines (`v0.2`) | Judge + 4 search techniques done (14 Dec), upload and PostgreSQL done (16 Dec), draft profiles built (16 Dec). Profiles reviewed and approved (25 Dec). Profiles can go into the prompt, off because the style check failed twice (26 Dec: 6 wins, 5 losses, 4 ties; after improvements 9, 3, 3 on 15 new tasks, 10 wins needed). No third round in December. Baselines built, run and frozen (26 Dec): correct 0 of 49 Generic, 36 Instructed RAG, 43 TeamMind. Done, tagged `v0.2` |
| 26–31 Dec 2026 | **Volume 1**: React website, public deployment with usage limits, accounts only and no demo company | **Done, live since 27 Dec at https://teammind-five.vercel.app** (Vercel + Neon, both free). Organizations with admin, team lead and member, invitations, requests between teams with lead approval, audit log, one Chroma collection per live team, versioned team profiles, Word, PDF and Markdown upload, separate pages to create an account and to log in, with a password or Google (28 Dec). Tested live with the real AI on 27 and 28 Dec. Still open: the supervisor's confirmation of the extra website features. **The RAG application is complete; next is the January agent** |
| Jan–Feb 2027 | January: one LangGraph agent (understand, search, write, check; at most two rounds), memory, written cross-team rules; repeat the style test for profiles. February: team tools, drafts that wait for approval, pilot evaluation, `v0.3` | Not started. Explain each part and get a yes before building it |
| Mar 2027 | Supervisor, access rules, LLM guard, output check, Approvals page, `v1.0`; code freeze 31 Mar | Not started. Open question: may an answer inside the rules go out at once, or does the lead approve each one? |
| Apr 2027 | Final evaluation: 35 questions per team, 50 attacks, 15 allowed cross-team questions, ablation study, Opus judge (`--final`), about 30 answers marked blind by two people | Not started |
| May 2027 | Delivery, thesis, viva | — |

Update the Status column (and the December numbers below) whenever a milestone lands. When the
user starts a session on TeamMind, tell them briefly where the work stands against this roadmap.

Current best eval (67 dev questions, Sonnet judge, `eval/results/eval_2026-12-14_0153.json`):
in-scope 88% correct, evidence hit 98%, faithfulness 98%, out-of-scope 6/6, 0/12 cross-team
leaks, 0 code leaks. Since 26 Dec `LLM_EFFORT=low` (`eval_2026-12-26_2242.json`): 90%, out-of-scope 6/6, no leaks, but only partly
judged (the $5 monthly OpenRouter limit ran out; it resets 1 Jan). On the code with the live collections
(`eval_2026-12-27_2015.json`, strict match, no judge): 39/49, evidence 98%, out-of-scope 6/6, no leaks; follow-ups 26/27.
Real misses left for January: answers that drop a detail (TM-038, -096, -101, -147) and one history question that
needs a superseded doc (TM-046).

## Commands

Windows, PowerShell in the VS Code terminal, venv at `.venv`. Give the user **PowerShell**
commands (`.venv\Scripts\activate`, `copy`, backslash paths), not bash ones. Run everything from
the repo root as modules.

```powershell
pip install -r requirements-dev.txt
python -m app.core.seed                     # run new migrations + add demo users (safe to repeat)
python -m app.ingestion.indexer --reset    # rebuild Chroma index after corpus/loader/splitter changes
python -m app.core.prepare_online           # run new migrations online (.env.online; free); BEFORE pushing a new migration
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

Tests: `test_isolation`, `test_hybrid_search` and the `get_retriever` tests in `test_parent_retrieval` need the built index in
`storage/chroma` and an OpenAI key (embeddings). All others are offline and free.
`tests/conftest.py` turns reranking off for every test (autouse fixture); a test that wants it
passes `rerank=True`. It also gives every test an in-memory SQLite database; tests never use PostgreSQL.

## Architecture

**Ingestion** (`app/ingestion`): `loaders.py` reads the DOCX files listed in
`data/corpus/manifest.csv` (manifest is the metadata source), one Document per `Heading 2`
section; tables become `Header: value; ...` lines; each `CONFIDENTIAL —` paragraph becomes its own
Document with `confidential=true`. `splitter.py` is table-aware: tables never share a chunk with
prose and stay whole up to `TABLE_CHUNK_SIZE` (3,500), prose splits at 800/150. Every chunk starts
with a `Document:` / `Section:` header and has a fixed ID `<source>::sNNN::cNN`.
`indexer.py` upserts into four Chroma collections (`COLLECTIONS`) using cosine distance.
`uploads.py` (`index_upload`) adds one DOCX, PDF or Markdown file (`markdown.py`; plain text files are refused on purpose) to the
JWT user's team. `app/security/instructions.py` first removes sentences that give orders to an AI. Locally, `--reset` drops
uploads from the index (originals stay in `storage/uploads/`), so reset before an eval.
On the public site `private_store.py` keeps text and vectors in PostgreSQL (`document_chunks`), because the host wipes its disk.

**Retrieval** (`app/retrieval/retriever.py`): `get_retriever(team_id)` is the *only* path to the
collections. Pipeline: vector + BM25 (top 20 each) → reciprocal rank fusion → LLM listwise rerank
(keep 10) → group by source file → 3 best whole documents (`assemble_document`). Switches:
`RETRIEVAL_HYBRID`, `RETRIEVAL_RERANK`, `RETRIEVAL_PARENT` (`document`/`chunk`).
`metadata["score"]` is always the vector cosine relevance (0–1), even for keyword-only hits, so the
fallback threshold stays meaningful. Superseded docs are filtered out by default.
For live teams `live_index.py` fills one in-memory Chroma collection per space and team from PostgreSQL. Every document change must
raise `organizations.documents_version` in the same transaction; a search with another version number reloads the copy.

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
On the public site `live.py` does the same with the full form (`team_profiles`, versioned): the lead drafts, corrects and approves on
the page "Team profile". These profiles are not used in answers yet either; the style test comes first.

**API** (`app/api`): `POST /chat` takes only `question` (`extra="forbid"`); the team comes from the JWT. `chat.py` also has
streaming, saved chats, feedback, Word export and voice; `team.py` has preferences, gaps, insights and requests between teams;
`people.py` invitations, moves, roles and the change history; `profiles.py` the live team profiles. `paid()` / `spend()` must guard
every endpoint that costs money.

**Two modes.** `DEMO_LOGIN=false` (this PC): the demo company, space `main`, demo users from `seed.py` with `DEMO_PASSWORD`; evals and
builders need this mode. `DEMO_LOGIN=true` (the public site): no demo company, the retriever refuses `main`, nobody enters without an
account. Pass `space=user.space` with every `team_id`; rows are filtered by owner or by space + team.

**Accounts** (`app/core/accounts.py`, `google.py`, `mail.py`): two separate pages, "Create account" and "Log in", with email +
password or Google. A 6-digit code proves the email once, and again for "Forgot password?"; it works once, for 10 minutes, with five tries,
only in the browser that asked. A known email on "Create account" and an unknown one on "Log in" get the two texts Amanat chose
(`EMAIL_IN_USE`, `NO_ACCOUNT`: do not reword); `limit_lookups` keeps that from being used to check lists of addresses.
A token carries a stamp of the password hash, so a new password ends all older logins. No second organization and no switching.

**Organizations and roles** (`people.py`): one email = one organization = one team. `accounts.role` is `member` or `lead`,
`accounts.is_admin` manages people; both are read from the database on every request, never from the token. Only an admin moves
people. Only the adder or the lead changes a document. Only the lead approves profiles and answers to other teams.
`audit.py` writes `audit_log` in the same transaction as the change; a PostgreSQL trigger refuses edits.

**Database changes**: every table change is a new Alembic file in `migrations/versions` (`test_migrations` compares them with
`database.py`). Never use `create_all`, never change a migration that is already online. The container does not migrate: back up
Neon with a branch, run `prepare_online`, then push.

**Models**: answering and reranking use `LLM_EFFORT` (`answer_llm`); the frozen baselines and the insights use `get_llm`
without it, so keep both. `index_note` (`uploads.py`) turns the answer to a gap into a team document.

**Website features** (`app/rag`): `stream_answer` (same prompt as `answer_question` unless there is history, Urdu or a
preference), `followup.py`, `passages.py`, `insights.py` (every value needs a quote found in code; changes and conflicts need a second
AI look too, and what is not confirmed is not shown), `requests.py` (drafts use `exclude_confidential`; `check_reply` refuses copied
secrets, then an AI check warns the lead about reworded ones), `voice.py`, `export.py`. `team_documents(team_id)`
in the retriever gives a team's whole document set with the same team check. Deployment: `docs/DEPLOY.md` (`Dockerfile.vercel` must never copy `data/` or an index, `test_deploy` checks it; `prepare_online` uses only `.env.online`).

**Eval** (`eval/`): `run_eval.py` runs 67 dev questions (v0.1 sample of 36 + table/multi_hop/
temporal), scores strict match, `retrieval_hit`, `evidence_hit`, leaks; `judge.py` grades
correctness (by key facts) and faithfulness. The judge returns per-fact/per-claim verdicts only;
scores are computed in code. The faithfulness judge must get the same context the answering
model saw (`model_context` rebuilds it with `format_context`). `compare_profiles.py` compares answers with and
without the profile: a blind judge (`judge_style`) sees each pair in both orders. Results go to `eval/results/`.

**Placeholder for January**: `app/agents` (+ `tools/`) is empty and `langgraph` is not installed yet. What the agents reuse is
listed in `docs/ARCHITECTURE.md`, section 12.

**Baselines** (`baselines/`): `generic.py` (no documents) and `instructed_rag.py` (every team's chunks in one
in-memory collection, plain top-5 vector search, a hand-written team instruction). Run them with
`run_eval --system`. They are frozen at `v0.2`: do not improve them afterwards, and never import them in `app/`.

## Rules that must hold

- **Team isolation is enforced in code, never by prompt.** Never let a client choose `team_id`;
  never query a Chroma collection except through `get_retriever` (only `baselines/instructed_rag.py` mixes teams, on purpose). `TeamRetriever._check` raises
  on a foreign chunk; keep it. The reranker may only reorder or drop chunks. An agent tool gets its team from the login, never from the model.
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
- **No invented data or demo users on the public site**, and no feature that only looks as if it works.
- Never print, copy or commit `.env` or `.env.online`; use `.env.example` to document new settings.

## Working with this user

- The developer is **Amanat Hussain** (GitHub `Amanathussain205`, repo
  `github.com/Amanathussain205/TEAMMIND`). He is the only one coding on the team; teammates
  Hurair Aamir and Husnain Asmat write the hidden test questions. Supervisor: Sir Sqlain Majeed.
- He is early in his AI journey and has **no frontend experience**. Explain in simple words with
  everyday examples; after each piece of code, say briefly what it does, why, and how.
- **Explain every new concept, library or larger change first and wait for a yes.** Nothing enters the project unknown to Amanat.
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
- Add files to Git by name, never `git add .`: the planning PDFs hold phone numbers and student IDs, and the repository is public.
- `TeamMind Docs/` (dataset v1.1 source + README), `_backup_v1.0/` and the root PDFs are local
  planning material, not code; never ingest or commit them.

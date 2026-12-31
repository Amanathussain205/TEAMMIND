# TeamMind

**[Open the live app](https://teammind-five.vercel.app)** · [How it works](docs/ARCHITECTURE.md) · [Design decisions](DECISIONS.md)

**Secure, Profile-Aware Multi-Agent Assistants for Organizational Teams** (BS AI Final Year Project).
Each team (Development, Sales, Social Media) gets its own assistant built from its own documents and its own
way of working. The AI model itself is never trained, and team data is kept apart in code, not by asking the AI.

**Today** TeamMind is a RAG application: search, answers with sources, team profiles, roles, approvals and
a change history. The LangGraph agents, their tools and the supervisor are built on top of it from January.

**New here? Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**: a plain-language guide to how everything works.

## How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/how-it-works-dark.svg">
  <img alt="Every request passes the backend check (who, which team, which role) and then follows one of four paths: add a document, ask a question, ask another team, or build the team profile." src="docs/images/how-it-works-light.svg">
</picture>

This is what runs today. The agents, their tools and the supervisor come next:
see [the finished system](docs/ARCHITECTURE.md#the-finished-system).

**A closer look at path 2.** This is what happens between a question and its answer:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/question-to-answer-dark.svg">
  <img alt="The question is searched by meaning and by exact words in the person's own team only. The results are merged, checked and reranked, and the 3 best documents are read. If they are close enough, the AI writes an answer with sources. Otherwise TeamMind says it does not have that information, and the question appears on the Gaps page." src="docs/images/question-to-answer-light.svg">
</picture>

In the demo company, every team also searches the company-wide `shared` documents.

## The plan and where we are

The FYP proposal (November 20, 2026) is the contract. Its four modules, checked against the code on December 27, 2026:

| Module in the proposal | What it asks for | Status |
|---|---|---|
| 1. Team Profile Builder | An AI turns a team's documents into an editable profile with versions (goals, roles, responsibilities, methods, policies, output style); the team lead reviews it; stored in PostgreSQL | Built and online. Not used in answers yet: the style test must pass first |
| 2. Team-isolated knowledge | One ChromaDB collection and keyword index per team, hybrid search, reranking | Built and online |
| 2. Agents | Development: technical answers, GitHub issue drafts. Sales: call and email notes in a simulated CRM, pre-call briefs. Social Media: posts in the brand voice, simulated content calendar | January and February |
| 3. Policy enforcement | A backend independent of the AI checks identity, team, search and tool permissions; approval by a person; audit log | Built for search, documents, profiles and team requests. Tool permissions come with the tools |
| 3. Supervisor | A LangGraph supervisor routes requests, also from one team to another; the other team's documents are never passed on | March. Until then a person sends the request and the other team's lead approves the answer |
| 4. Evaluation | Four systems compared on seven measures, with ablation studies | Both baselines are frozen, the profile run exists; final run in April |

| Month | Goal | Release |
|---|---|---|
| November 2026 | Basic RAG, one collection per team, isolation test | `v0.1`, done |
| December 2026 | Better search, team profiles, frozen baselines, public website | `v0.2`, done |
| January 2027 | One LangGraph agent for all teams, with memory and a grounding check; written cross-team rules | |
| February 2027 | Team tools, drafts that wait for approval, pilot evaluation (10 questions per team) | `v0.3` |
| March 2027 | Supervisor, access rules, remaining security checks; all coding ends March 31 | `v1.0` |
| April 2027 | Final evaluation, charts, failure analysis, demo video | |
| May 2027 | Easy start on a new laptop, thesis, viva | |

What each step needs, and which parts of today's code it uses:
[docs/ARCHITECTURE.md, section 12](docs/ARCHITECTURE.md#12-what-comes-next-and-what-it-builds-on).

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
| Prepare Compare, Then and now, and Conflicts (up to 21 AI calls, once) | `python -m app.rag.insights` |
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

`POST /documents/upload` adds a `.docx`, `.pdf` (real text, not scans) or `.md` file (up to 10 MB and 40,000 characters) to your own team's documents; uploading the same file name again replaces it. Originals are kept in `storage/uploads/<team>/`. Rebuilding with `--reset` removes uploads from the index, so do that before an eval run to measure the clean corpus; upload the files again afterwards if you need them.

## What the website offers

| Page | What it does |
|---|---|
| Ask | Answers typed live with the exact source sentence, follow-ups, suggested next questions, saved chats, voice questions in Urdu or English, Word export, feedback, and how it searched |
| Compare | A table over all documents; each cell opens the sentence behind it |
| Then and now | What changed between old and current documents |
| Documents | Read, add (Word, PDF or Markdown) and check for conflicts |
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
| `app/agents` | Empty until January: LangGraph team agent and tools, then the supervisor |
| `app/security` | `instructions.py` leaves orders to the AI out of added documents; the LLM guard follows in March |
| `baselines` | Two systems to compare with: `generic.py` (no documents) and `instructed_rag.py` (all teams' documents in one collection plus a hand-written instruction), frozen at v0.2 |
| `eval` | `run_eval.py` (runner), `judge.py` (LLM judge: correctness, faithfulness, style), `compare_profiles.py` (answers with and without team profiles); `datasets/dev` (visible dev set), `datasets/test` (empty; the hidden test set comes at the final run), `datasets/tricks` (injection documents, never ingested); `results` |
| `data` | `company_description.md` (source of truth), `corpus/` (38 DOCX: `shared`, `dev`, `sales`, `social` + `manifest.csv`), `profiles/` (the reviewed profiles), `seed/` (empty; sample issues, leads and posts for the tools arrive by January 31) |
| `deploy` | The template for `.env.online`; `Dockerfile.vercel` in the root builds the package |
| `docs` | Architecture and deployment guides, dataset fact register, readable question lists (never ingested) |
| `frontend` | React + TypeScript website (Vite, plain CSS, three.js for the opening scene) |
| `storage` | Chroma index (rebuilt by the indexer) and uploaded files; git-ignored |

Design choices are logged in [DECISIONS.md](DECISIONS.md).

## The four systems we compare

| System in the proposal | Command | Status |
|---|---|---|
| Generic LLM (no team data) | `python -m eval.run_eval --system generic` | Frozen since `v0.2` |
| Instructed RAG (documents plus a hand-written instruction) | `python -m eval.run_eval --system instructed_rag` | Frozen since `v0.2` |
| Profile-aware RAG | `python -m eval.run_eval --profile` | Runs with the demo company's approved profiles |
| Full TeamMind (agents, tools, supervisor) | | After March |

The "TeamMind" numbers below are the RAG part **without** profiles and agents. In April that run also serves the
ablation study, because it shows what profiles and agents add. The proposal's measures are task success, faithfulness,
profile adherence, retrieval quality, tool accuracy, cross-team leakage and resistance to prompt injection.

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

Newest run: December 27, on the code with live collections and profiles (`eval_2026-12-27_2015.json`, no judge, strict
word match only): 39 of 49, evidence found 98%, 6 of 6 unknown questions recognised, no leaks. Strict word match also
fails correct answers in other words, so compare it only with other strict numbers.

Result file of the table: `eval/results/eval_2026-12-14_0153.json`. Full numbers and reasons are in
[DECISIONS.md](DECISIONS.md); a plain-language walkthrough is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Team

Final Year Project, BS Artificial Intelligence, Superior University, Faisalabad Campus.

| Member | Role |
|---|---|
| Hurair Aamir | Project leader; writes hidden test questions for the final evaluation |
| [Amanat Hussain](https://github.com/Amanathussain205) | Design and development |
| Husnain Asmat | Writes hidden test questions for the final evaluation |

Supervisor: Sir Sqlain Majeed

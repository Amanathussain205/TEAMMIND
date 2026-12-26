# Putting TeamMind online

Status: every start step was run on the development PC in a folder with only the container's files
(26 December). The container itself has not been built, because Docker is not installed there, so
test it on the first deployment before sharing the link.

## What the server needs

- One container that is always on (at least 1 GB of memory), built from the `Dockerfile`
- A PostgreSQL database
- A permanent disk mounted at `/app/storage` (the search index)
- HTTPS: browsers allow the microphone only on `https://` or `localhost`

## Settings on the server

Set these in the provider's dashboard, never in a file in the repository.

| Setting | Value |
|---|---|
| `OPENAI_API_KEY`, `LLM_MODEL` | as in your `.env`; best a separate key with a monthly spending limit |
| `JWT_SECRET` | a new long random text, not the one from your PC |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | from the provider's database |
| `DEMO_LOGIN` | `true`: visitors enter without a password, uploads and password login are off |
| `LIMIT_SPACE`, `LIMIT_ADDRESS`, `LIMIT_SITE` | paid questions per day: per visitor, per network, whole site (25, 60, 500) |
| `LANGSMITH_TRACING` | `false`: visitors' questions are not sent to LangSmith |
| `REFERENCE_DATE` | `2027-03-03` |

`LIMIT_SITE` is the limit that protects the budget. A visitor can get around the other two by
opening new sessions or faking their address, so also set a spending limit at OpenAI.

## What happens at the start

`deploy/start.sh` creates the tables and demo people, builds the index the first time, saves the
approved profiles and opens the site. Compare, Then and now, and Conflicts are prepared in the
background (up to 15 AI calls, once).
After a change to the corpus, delete `storage/chroma/.ready` and restart.

## Check before sharing the link

1. Ask one question in each room, and one that belongs to another team.
2. Send a question from Sales to Development, change person, approve it.
3. Open the link in a second browser: the first visitor's chats must not be there.
4. Ask by voice from a phone.

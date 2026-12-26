# Putting TeamMind online

**Where:** the app on Vercel (Hobby plan), the database on Neon (Free plan). Both cost $0.
OpenAI usage is separate and limited to $5 a month. Why these two: `DECISIONS.md`, 2026-12-27.

**Status:** not online yet. The app was tested on the development PC in a folder with only the
package's files. The container itself has never been built, because Docker is not installed there, so
the first build on Vercel is also its first test.

## How it works online

- `Dockerfile.vercel` builds the website and the API into one container. Vercel wakes it up when
  someone visits and stops it after 5 minutes without visitors.
- **Search index:** packed with the app in `deploy/index`, because Vercel's disk is wiped at every
  stop. It holds only the fictional corpus, never uploads.
- **Database:** chats, gaps, requests and daily limits are in Neon, so they survive a stop.
- **Preparation:** done once from the PC with `prepare_online`, not at every start.

## First deployment

Never paste a password or key into a chat, a file in the repository or a screenshot.

### 1. Push the code

Vercel builds what is on GitHub, so commit and push first.

### 2. Create the database (Neon)

1. Log in at https://neon.com and create a new project named `teammind`. For the region, pick
   US East (N. Virginia) if it is offered, because Vercel runs new projects there by default.
2. Open **Connect** and switch **Connection pooling** off.
3. You see an address like `postgresql://USER:PASSWORD@HOST/NAME?sslmode=require`.
   These four parts are needed below.

### 3. Prepare the database from the PC

```powershell
.venv\Scripts\activate
copy deploy\online.env.example .env.online
```

Open `.env.online`, fill in the four parts and save. Git ignores this file. Then:

```powershell
python -m app.core.prepare_online
```

It creates the tables and demo users, saves the profiles and prepares Compare, Then and now, and
Conflicts (up to 15 AI calls, a few cents, only the first time). It must end with
`The online database is ready.`

### 4. Create the OpenAI key

At https://platform.openai.com create a new **project** named `teammind-online`, set its monthly
limit to $5, and create a key inside it. Check whether the limit really stops requests or only sends
an alert. If it only alerts, use prepaid credit with automatic recharge switched off.

### 5. Create the Vercel project

1. At https://vercel.com choose **Add New > Project** and import the `TEAMMIND` repository.
2. **Framework Preset** must be **Container**. If it shows FastAPI or something else, change it.
3. Add the settings below under **Environment Variables**.
4. Press **Deploy**.

| Setting | Value |
|---|---|
| `OPENAI_API_KEY` | the new key from step 4 |
| `LLM_MODEL` | the same as in your `.env` |
| `JWT_SECRET` | a new long random text: `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `DB_HOST`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | the same as in `.env.online` |
| `DB_SSLMODE` | `require` |
| `DEMO_LOGIN` | `true` (visitors enter without a password; uploads and password login are off) |

Leave everything else out: the defaults are right (100 paid questions a day for the whole site, 25 per
visitor, 60 per network). Without LangSmith settings, visitors' questions are not sent to LangSmith.

`LIMIT_SITE` protects the budget. A visitor can get around the other two by opening new sessions.

### 6. Check before sharing the link

1. Ask one question in each room, and one that belongs to another team.
2. Send a question from Sales to Development, change person, approve it.
3. Open the link in a second browser: the first visitor's chats must not be there.
4. Ask by voice from a phone.
5. Leave the site alone for 10 minutes, open it again and note how long it takes to wake up.

## Later changes

- **Code:** after a push to `main`, Vercel builds and publishes the new version by itself.
- **Corpus, loader or splitter:** run `python -m app.ingestion.indexer --reset` (this PC),
  `python -m app.ingestion.indexer --pack` (public site) and `python -m app.core.prepare_online`,
  then commit and push. `tests/test_deploy.py` fails if the packed index is out of date.

## If something goes wrong

| What you see | Likely reason |
|---|---|
| The build fails | Read the last lines of the build log in Vercel |
| "The database is not available" | A wrong `DB_...` value, or `DB_SSLMODE` is missing |
| The page opens but answers fail | The OpenAI key, its limit, or `LLM_MODEL` |
| "The demo has reached its limit for today" | `LIMIT_SITE` is used up; it starts again the next day |
| Vercel can't run it well | Use Render with the same file (set the Dockerfile path to `Dockerfile.vercel`) and the same database |

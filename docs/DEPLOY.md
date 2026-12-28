# Putting TeamMind online

**Where:** the app on Vercel (Hobby plan), the database on Neon (Free plan). Both cost $0.
OpenAI usage is separate and limited to $5 a month. Why these two: `DECISIONS.md`, 2026-12-27.

**Status:** online since 27 Dec 2026, first with an older version that still showed the demo company.
The version described here has accounts only and no demo company.

## How it works online

- `Dockerfile.vercel` builds the website and the API into one container. Vercel wakes it up when
  someone visits and stops it after 5 minutes without visitors.
- **Accounts only:** the container sets `DEMO_LOGIN=true`. Each account has its own organization with a private space that starts
  empty and holds only the Word, PDF and Markdown files its owner adds.
- **No demo company:** its documents, people and profiles are not in the container, and the code
  refuses to open them on the public site.
- **Database:** documents (text and search vectors), chats, gaps, requests and daily limits are in Neon,
  so they survive a stop. Vercel's own disk is wiped at every stop, so nothing is kept there. The ChromaDB
  collections live in memory and are filled again from Neon when a team asks its first question.
- **Limits per organization:** 20 documents, 4 MB per file, 200,000 characters per team. Neon's free plan
  holds 0.5 GB in total.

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

It creates the tables, or updates them without losing data. If the demo company is still in the database, it lists what it will delete and
waits until you type `yes`; accounts and their data stay. It is free and must end with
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
| `DEMO_LOGIN` | not needed, the container sets it. If it is there, it must be `true` |
| `PUBLIC_URL` | type **Config**, not Secret (Vercel refuses a secret whose name starts with `PUBLIC_`): the site's address, such as `https://teammind.vercel.app` (no slash at the end). Vercel shows it after the first deployment: add it then and redeploy |
| `SMTP_USER`, `SMTP_PASSWORD` | from step 6; without them, the forms for email and password are hidden. **Without step 6 or 7 nobody can log in** |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | from step 7; without them, the Google button is hidden |

Leave everything else out: the defaults are right (100 paid questions a day for the whole site, 25 per
visitor, 60 per network). Without LangSmith settings, visitors' questions are not sent to LangSmith.

`LIMIT_SITE` protects the budget. The others, per person (25), per organization (60) and per network (60),
only stop one visitor from using it all.

### 6. Email codes (Gmail)

Use a separate Gmail account for the site, because visitors see its address.

1. In that Google account switch on **2-Step Verification**.
2. Open https://myaccount.google.com/apppasswords, create an app password named `TeamMind` and copy it.
3. Set `SMTP_USER` to the Gmail address and `SMTP_PASSWORD` to the app password.

Changing the Google password deletes the app password: then create a new one. Gmail sends about 500 emails a day;
the site stops at 400.

### 7. Continue with Google

1. At https://console.cloud.google.com create a project named `TeamMind`.
2. Open **Google Auth Platform** and fill in the app name and email. Choose **External**.
3. Under **Clients** create a client of type **Web application**. Add these **Authorized redirect URIs**:
   - this PC: `http://127.0.0.1:8000/auth/google/callback`
   - the site: its real address followed by `/auth/google/callback`, as one line. For example, if the site is
     `https://teammind.vercel.app`, add `https://teammind.vercel.app/auth/google/callback`.
4. Copy the client ID and secret into the two settings.
5. Under **Branding** fill in the site's address as the home page, the address followed by `/privacy.html` as the privacy
   policy, and the address without `https://` as an authorized domain. Do not add a logo: Google then has to review the app first.
6. Under **Audience** press **Publish app**. Until then only listed test users can sign in.

### 8. Check before sharing the link

0. Create an account with email and password, and one with Google. Check that the code arrives. Log out and in again, and try
   "Forgot password?". A used email on "Create account" and an unknown one on "Log in" must show their messages.

1. A new account must be empty: no documents, chats or suggestions. Add a file, ask about it, delete it.
2. On **People**, invite a second Google account to Sales. Log in with it in a private window and join. Each side must
   see only its own team's documents. Send a question from Sales, and approve the answer as the lead of Development.
3. Open the link in a second browser with another account: the first one's documents and chats must not be there.
4. Ask by voice from a phone.
5. Leave the site alone for 10 minutes, open it again and note how long it takes to wake up.

## Later changes

- **Code:** after a push to `main`, Vercel builds and publishes the new version by itself.
- **A new migration** (a new file in `migrations/versions`): first copy the database, then run
  `python -m app.core.prepare_online`, then push. The new code needs the new tables. To copy it, open the project in
  Neon, then **Branches** > **New branch**, choose **Branch data and schema** and set **Auto-delete** to 7 days.
- **Embedding model or splitter:** documents people already added keep their old vectors, so they would
  have to add them again.

## If something goes wrong

| What you see | Likely reason |
|---|---|
| The build fails | Read the last lines of the build log in Vercel |
| "The database is not available" | A wrong `DB_...` value, or `DB_SSLMODE` is missing |
| "Something went wrong" at login or when adding a file | `prepare_online` was not run, so the tables are old |
| The page opens but answers fail | The OpenAI key, its limit, or `LLM_MODEL` |
| No code arrives | Spam folder first; then `SMTP_USER` / `SMTP_PASSWORD` and the Vercel log |
| Google says `redirect_uri_mismatch` | The address in Google differs from `PUBLIC_URL` + `/auth/google/callback` |
| "TeamMind has reached its limit for today" | `LIMIT_SITE` is used up; it starts again the next day |
| Vercel can't run it well | Use Render with the same file (set the Dockerfile path to `Dockerfile.vercel`) and the same database |

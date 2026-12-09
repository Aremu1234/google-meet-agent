# Google Meet Agent

A small agent application you deploy yourself. Tell it to create a Google
Meet link instantly, or schedule a meeting for a specific day and time —
it creates a Google Calendar event with a Google Meet conference attached
and shows you the join link immediately.

It uses only the Python 3.11+ standard library. There is nothing to
`pip install`.

## What it can do

Type a command in the web UI:

- `Create a Google Meet now`
- `Create an instant meeting called Team Sync for 45 minutes`
- `Schedule a meeting tomorrow at 3pm called Project Review`
- `Schedule a meeting on Friday at 10:30am for 1 hour`
- `Schedule a meeting on 2026-12-15 at 14:30 titled Planning`
- `Schedule a meeting on 15 December 2026 at 3:30pm with ada@example.com`

Including guest email addresses sends them a calendar invitation with the
Meet link. There is also a form if you prefer picking the date and time.

## 1. Create your Google OAuth credentials (one time, ~5 minutes)

1. Go to the [Google Cloud Console](https://console.cloud.google.com/) and
   create (or pick) a project.
2. Open **APIs & Services → Library**, search for **Google Calendar API**,
   and click **Enable**.
3. Open **APIs & Services → OAuth consent screen**:
   - User type: **External** (or Internal if you use Google Workspace).
   - Fill in the app name and your email.
   - Under **Test users**, add the Google account whose calendar the agent
     will create meetings on. (While the app is in "Testing" mode, only
     test users can connect — that is fine for personal use.)
4. Open **APIs & Services → Credentials → Create credentials → OAuth
   client ID**:
   - Application type: **Web application**.
   - Under **Authorized redirect URIs**, add:
     - `http://localhost:8080/oauth2callback` for local use, and/or
     - `https://your-domain.example/oauth2callback` for your deployment.
   - Copy the **Client ID** and **Client secret**.

## 2. Configure and run locally

```bash
cp .env.example .env
# Edit .env: paste your GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET,
# and set APP_PASSWORD and SESSION_SECRET to long random values.
python3 app.py
```

Open <http://localhost:8080>, unlock with your app password (if set),
click **Connect Google Calendar**, approve access, and start creating
meetings.

## 3. Deploy it

**Recommended: Railway.** See [DEPLOY_RAILWAY.md](DEPLOY_RAILWAY.md) for
the full step-by-step guide, including the persistent volume that keeps
your Google connection alive across redeploys.

Any host that runs Python or Docker works. The app reads `PORT` from the
environment and binds to `0.0.0.0` by default.

**Docker:**

```bash
cp .env.example .env   # fill in your values; set GOOGLE_REDIRECT_URI to your public URL
docker compose up -d --build
```

**Render / Railway / Fly.io / a VPS:** use the included `Dockerfile`, or
set the start command to `python3 app.py`, and add the environment
variables from `.env.example` in the host's dashboard. Remember to:

- set `GOOGLE_REDIRECT_URI` to `https://your-domain.example/oauth2callback`
  and add that exact URI to your OAuth client in Google Cloud;
- set a strong `APP_PASSWORD`;
- attach a persistent disk/volume and point `TOKEN_FILE` at it
  (for example `/data/token.json`), otherwise you will need to reconnect
  Google Calendar after every redeploy.

## Configuration

| Variable | Required | Purpose |
| --- | --- | --- |
| `GOOGLE_CLIENT_ID` | Yes | OAuth client ID from Google Cloud |
| `GOOGLE_CLIENT_SECRET` | Yes | OAuth client secret |
| `GOOGLE_REDIRECT_URI` | Yes | Must match an authorized redirect URI exactly |
| `APP_PASSWORD` | Recommended | Password to unlock the app UI |
| `SESSION_SECRET` | Recommended | Signs login cookies; use a long random string |
| `TIMEZONE` | No | Default timezone, e.g. `Africa/Lagos` (browser timezone wins in the UI) |
| `HOST` / `PORT` | No | Bind address/port (default `0.0.0.0:8080`) |
| `TOKEN_FILE` | No | Where the Google refresh token is stored (default `data/token.json`) |

## API

Once Google Calendar is connected, you can also drive the agent over HTTP:

```bash
# Instant Meet link
curl -X POST http://localhost:8080/api/command \
  -H 'Content-Type: application/json' \
  -d '{"command": "Create a Google Meet now called Team Sync"}'

# Scheduled meeting
curl -X POST http://localhost:8080/api/meetings \
  -H 'Content-Type: application/json' \
  -d '{
        "mode": "schedule",
        "title": "Project Review",
        "date": "2026-12-15",
        "time": "15:00",
        "duration_minutes": 45,
        "attendees": ["ada@example.com"],
        "timezone": "Africa/Lagos"
      }'
```

Both return JSON with `meet_link`, `event_link`, `start`, and `end`.
If `APP_PASSWORD` is set, log in first via `POST /api/login` and reuse
the session cookie.

## Security notes

- This is a **single-user** personal app: it connects one Google account
  and stores that account's refresh token in `TOKEN_FILE` (permissions
  `0600`). Treat that file like a password and never commit it.
- Always set `APP_PASSWORD` and serve over HTTPS when deploying publicly —
  anyone who can use the app can create meetings on the connected account.
- The app requests only the `calendar.events` scope, so it can create and
  edit calendar events but cannot read your email or files.
- To revoke access, click **Disconnect** in the app and/or remove the app
  at <https://myaccount.google.com/permissions>.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## Project layout

```
app.py                  Web server, Google OAuth, Calendar API calls
agent.py                Plain-English command parser
public/index.html       Web UI (no build step, no external assets)
tests/test_agent.py     Parser and payload tests
DEPLOY_RAILWAY.md       Step-by-step Railway deployment guide
Dockerfile              Container deployment
docker-compose.yml      One-command Docker deployment with a data volume
.env.example            Configuration template
```

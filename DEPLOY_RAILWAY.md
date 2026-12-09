# Deploy the Google Meet Agent on Railway

Railway is the recommended host for this app because it can build the
included `Dockerfile`, gives the service a public HTTPS domain, and can
attach a persistent volume so the Google connection survives redeploys.

## 1. Put the code on GitHub

Create a **private** GitHub repository (for example `google-meet-agent`)
and upload the **contents** of this folder, so `Dockerfile`, `app.py`,
and `agent.py` sit at the root of the repository — not inside a nested
`google-meet-agent/` folder.

Do not upload a real `.env` file or `data/token.json`. The included
`.gitignore` already excludes them.

## 2. Create the Railway service

1. Sign in at <https://railway.com> (signing in with GitHub is easiest).
2. Click **New Project → Deploy from GitHub repo** and select your
   repository.
3. Railway detects the `Dockerfile` at the repository root and builds it.
   The first deploy may finish before Google sign-in is configured; that
   is fine.

## 3. Generate the public domain

1. Open the service, then **Settings → Networking → Public Networking**.
2. Click **Generate Domain**. If Railway asks for a target port, choose
   the port it detects for the running service.
3. Note the domain, for example
   `google-meet-agent-production.up.railway.app`. Your app URL is
   `https://` + that domain.
4. Optional but recommended: in **Settings**, set the healthcheck path
   to `/health`.

Do not set a `PORT` variable yourself — Railway provides one and the app
reads it automatically.

## 4. Attach a persistent volume (important)

The app stores the Google refresh token in a file. Without a volume, that
file is lost on redeploy and you would have to reconnect Google Calendar
every time.

1. On the project canvas, right-click the service (or use the command
   palette) and choose **Attach Volume**.
2. Set the mount path to exactly:

   ```
   /app/data
   ```

## 5. Add the service variables

Open the service's **Variables** tab and add:

| Variable | Value |
| --- | --- |
| `GOOGLE_CLIENT_ID` | From your Google Cloud OAuth client |
| `GOOGLE_CLIENT_SECRET` | From your Google Cloud OAuth client |
| `GOOGLE_REDIRECT_URI` | `https://YOUR-RAILWAY-DOMAIN/oauth2callback` |
| `APP_PASSWORD` | A long random password only you know |
| `SESSION_SECRET` | A different long random string |
| `TIMEZONE` | `Africa/Lagos` |
| `TOKEN_FILE` | `/app/data/token.json` |
| `RAILWAY_RUN_UID` | `0` |

`RAILWAY_RUN_UID=0` is needed because Railway volumes are mounted as the
root user and this app's Docker image otherwise runs as a non-root user
that could not write the token file to the volume.

After adding variables, redeploy the service if Railway does not do it
automatically.

## 6. Finish the Google OAuth setup

In Google Cloud Console (see the main README for the full walkthrough):

1. Enable the **Google Calendar API**.
2. Configure the OAuth consent screen and add your Google account as a
   **test user** while the app is in Testing mode.
3. On your **Web application** OAuth client, add this exact authorized
   redirect URI (replace the domain with yours):

   ```
   https://YOUR-RAILWAY-DOMAIN/oauth2callback
   ```

It must match `GOOGLE_REDIRECT_URI` character for character, including
`https://` and with no trailing slash.

## 7. Connect and test

1. Open `https://YOUR-RAILWAY-DOMAIN`.
2. Unlock with your `APP_PASSWORD`.
3. Click **Connect Google Calendar** and approve access.
4. Test: `Create a Google Meet now called Test` — you should get a Meet
   link immediately.
5. Test scheduling: `Schedule a meeting tomorrow at 3pm called Test`.
6. Redeploy or restart the service in Railway, reload the page, and
   confirm it still says **Google Calendar connected**. That proves the
   volume is working.

## Troubleshooting

- **Build fails with `dockerfile invalid: docker VOLUME ... is not
  supported, use Railway Volumes`:** the `Dockerfile` must not contain a
  `VOLUME` instruction — Railway manages volumes itself. Remove that line
  (persistence comes from the Railway Volume attached in step 4) and
  redeploy.
- **`redirect_uri_mismatch` from Google:** the redirect URI in Google
  Cloud and `GOOGLE_REDIRECT_URI` in Railway differ. Copy the Railway
  domain again and check for a trailing slash.
- **"Google sign-in is not configured":** `GOOGLE_CLIENT_ID` or
  `GOOGLE_CLIENT_SECRET` is missing in Railway variables, or the service
  has not redeployed since you added them.
- **It asks you to reconnect after every deploy:** the volume is missing
  or mounted somewhere other than `/app/data`, or `TOKEN_FILE` is not
  `/app/data/token.json`.
- **Permission error writing the token:** `RAILWAY_RUN_UID` is not set
  to `0`.
- **The page is slow to load after being idle:** on Railway's Free plan
  the service can sleep when idle. The Hobby plan keeps it always on.
- **Check the logs:** Railway service → **Deployments → View Logs**. The
  app prints a warning at startup if Google credentials or
  `APP_PASSWORD` are missing.

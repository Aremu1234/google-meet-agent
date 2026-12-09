#!/usr/bin/env python3
"""Google Meet Agent — a small, dependency-free web app.

Tell it to create an instant Google Meet link, or to schedule a meeting
for a specific day and time. It creates a Google Calendar event with a
Google Meet conference attached and returns the join link immediately.

Only the Python 3.11+ standard library is used, so deployment is simply:

    python3 app.py

Configuration comes from environment variables (see .env.example).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from agent import MeetingRequest, parse_command

BASE_DIR = Path(__file__).resolve().parent
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
CALENDAR_EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
GOOGLE_SCOPE = "https://www.googleapis.com/auth/calendar.events"


def load_dotenv(path: Path = BASE_DIR / ".env") -> None:
    """Load KEY=value lines from .env without overriding real env vars."""
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_dotenv()


class Config:
    def __init__(self) -> None:
        self.host = os.getenv("HOST", "0.0.0.0")
        self.port = int(os.getenv("PORT", "8080"))
        self.client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
        self.client_secret = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
        self.redirect_uri = os.getenv(
            "GOOGLE_REDIRECT_URI", f"http://localhost:{self.port}/oauth2callback"
        ).strip()
        self.timezone = os.getenv("TIMEZONE", "Africa/Lagos").strip() or "Africa/Lagos"
        self.app_password = os.getenv("APP_PASSWORD", "")
        self.session_secret = (
            os.getenv("SESSION_SECRET", "").strip()
            or self.client_secret
            or secrets.token_hex(32)
        )
        self.token_file = Path(os.getenv("TOKEN_FILE", str(BASE_DIR / "data" / "token.json")))

    @property
    def google_configured(self) -> bool:
        return bool(self.client_id and self.client_secret)


CONFIG = Config()


# --------------------------------------------------------------------------
# Token storage (single-user personal app: one Google account, stored locally)
# --------------------------------------------------------------------------

def load_token() -> dict | None:
    try:
        data = json.loads(CONFIG.token_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) and data.get("refresh_token") else None


def save_token(token: dict) -> None:
    CONFIG.token_file.parent.mkdir(parents=True, exist_ok=True)
    existing = load_token() or {}
    # Google only returns a refresh token on first consent; keep the old one.
    if not token.get("refresh_token") and existing.get("refresh_token"):
        token["refresh_token"] = existing["refresh_token"]
    if "expires_in" in token:
        token["expires_at"] = int(time.time()) + int(token.pop("expires_in"))
    CONFIG.token_file.write_text(json.dumps(token), encoding="utf-8")
    try:
        CONFIG.token_file.chmod(0o600)
    except OSError:
        pass


def google_connected() -> bool:
    return load_token() is not None


def _post_form(url: str, fields: dict) -> dict:
    body = urllib.parse.urlencode(fields).encode()
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def exchange_code_for_token(code: str) -> dict:
    token = _post_form(
        GOOGLE_TOKEN_URL,
        {
            "code": code,
            "client_id": CONFIG.client_id,
            "client_secret": CONFIG.client_secret,
            "redirect_uri": CONFIG.redirect_uri,
            "grant_type": "authorization_code",
        },
    )
    save_token(token)
    return token


def get_access_token(force_refresh: bool = False) -> str:
    token = load_token()
    if not token:
        raise PermissionError("Google Calendar is not connected yet. Connect it first.")
    if (
        not force_refresh
        and token.get("access_token")
        and int(token.get("expires_at", 0)) > int(time.time()) + 60
    ):
        return token["access_token"]

    refreshed = _post_form(
        GOOGLE_TOKEN_URL,
        {
            "refresh_token": token["refresh_token"],
            "client_id": CONFIG.client_id,
            "client_secret": CONFIG.client_secret,
            "grant_type": "refresh_token",
        },
    )
    save_token(refreshed)
    return refreshed["access_token"]


# --------------------------------------------------------------------------
# Google Calendar
# --------------------------------------------------------------------------

def build_event_payload(meeting: MeetingRequest) -> dict:
    payload: dict = {
        "summary": meeting.title,
        "start": {"dateTime": meeting.start.isoformat(), "timeZone": meeting.timezone},
        "end": {"dateTime": meeting.end.isoformat(), "timeZone": meeting.timezone},
        "conferenceData": {
            "createRequest": {
                "requestId": uuid.uuid4().hex,
                "conferenceSolutionKey": {"type": "hangoutsMeet"},
            }
        },
    }
    if meeting.description:
        payload["description"] = meeting.description
    if meeting.attendees:
        payload["attendees"] = [{"email": email} for email in meeting.attendees]
    return payload


def extract_meet_link(event: dict) -> str | None:
    if event.get("hangoutLink"):
        return event["hangoutLink"]
    for entry in event.get("conferenceData", {}).get("entryPoints", []):
        if entry.get("entryPointType") == "video" and entry.get("uri"):
            return entry["uri"]
    return None


def create_google_meet_event(meeting: MeetingRequest) -> dict:
    """Create the calendar event + Meet link. Returns a small result dict."""
    query = urllib.parse.urlencode(
        {
            "conferenceDataVersion": "1",
            "sendUpdates": "all" if meeting.attendees else "none",
        }
    )
    url = f"{CALENDAR_EVENTS_URL}?{query}"
    body = json.dumps(build_event_payload(meeting)).encode()

    for attempt in range(2):
        request = urllib.request.Request(
            url,
            data=body,
            headers={
                "Authorization": f"Bearer {get_access_token(force_refresh=attempt == 1)}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                event = json.loads(response.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as error:
            if error.code == 401 and attempt == 0:
                continue  # access token may have been revoked/expired early
            detail = error.read().decode("utf-8", "replace")
            raise RuntimeError(f"Google Calendar rejected the request ({error.code}): {detail}") from error
        except urllib.error.URLError as error:
            raise RuntimeError(f"Could not reach Google Calendar: {error.reason}") from error

    meet_link = extract_meet_link(event)
    if not meet_link:
        raise RuntimeError(
            "The calendar event was created, but Google did not return a Meet link. "
            f"Open the event to check it: {event.get('htmlLink', '')}"
        )
    return {
        "meet_link": meet_link,
        "event_link": event.get("htmlLink"),
        "event_id": event.get("id"),
        "title": meeting.title,
        "start": meeting.start.isoformat(),
        "end": meeting.end.isoformat(),
        "timezone": meeting.timezone,
        "attendees": meeting.attendees,
        "action": meeting.action,
    }


# --------------------------------------------------------------------------
# Signed cookies (app password session + OAuth state)
# --------------------------------------------------------------------------

def _sign(value: str) -> str:
    digest = hmac.new(
        CONFIG.session_secret.encode(), value.encode(), hashlib.sha256
    ).hexdigest()
    return f"{value}.{digest}"


def _verify(signed: str | None) -> str | None:
    if not signed or "." not in signed:
        return None
    value, _ = signed.rsplit(".", 1)
    return value if hmac.compare_digest(_sign(value), signed) else None


def make_session_cookie() -> str:
    expiry = str(int(time.time()) + 7 * 24 * 60 * 60)
    return _sign(f"session:{expiry}")


def make_oauth_state() -> str:
    return _sign(f"oauth:{int(time.time())}:{secrets.token_hex(8)}")


def valid_oauth_state(state: str | None) -> bool:
    value = _verify(state)
    if not value or not value.startswith("oauth:"):
        return False
    try:
        issued = int(value.split(":")[1])
    except (IndexError, ValueError):
        return False
    return int(time.time()) - issued < 600


# --------------------------------------------------------------------------
# Structured form requests
# --------------------------------------------------------------------------

def meeting_from_form(data: dict) -> MeetingRequest:
    tz_name = str(data.get("timezone") or CONFIG.timezone)
    try:
        zone = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        zone, tz_name = ZoneInfo(CONFIG.timezone), CONFIG.timezone

    title = str(data.get("title") or "").strip() or "Meeting"
    duration = int(data.get("duration_minutes") or 30)
    if duration < 5 or duration > 24 * 60:
        raise ValueError("Duration must be between 5 minutes and 24 hours.")

    raw_attendees = data.get("attendees") or []
    if isinstance(raw_attendees, str):
        raw_attendees = [part.strip() for part in raw_attendees.replace(";", ",").split(",")]
    attendees = [str(email).strip() for email in raw_attendees if str(email).strip()]
    for email in attendees:
        if "@" not in email or "." not in email.rsplit("@", 1)[-1]:
            raise ValueError(f"'{email}' does not look like an email address.")

    mode = str(data.get("mode") or "instant")
    if mode == "instant":
        start = datetime.now(zone).replace(second=0, microsecond=0)
        if title == "Meeting":
            title = "Instant meeting"
    else:
        date_value = str(data.get("date") or "").strip()
        time_value = str(data.get("time") or "").strip()
        if not date_value or not time_value:
            raise ValueError("Pick a date and a time for the scheduled meeting.")
        try:
            start = datetime.strptime(f"{date_value} {time_value}", "%Y-%m-%d %H:%M").replace(
                tzinfo=zone
            )
        except ValueError as error:
            raise ValueError("Use a valid date and time.") from error
        if start <= datetime.now(zone):
            raise ValueError("That date and time is in the past. Please choose a future time.")

    return MeetingRequest(
        action=mode,
        title=title[:200],
        start=start,
        end=start + timedelta(minutes=duration),
        timezone=tz_name,
        attendees=attendees,
        description=str(data.get("description") or "").strip(),
    )


# --------------------------------------------------------------------------
# HTTP handler
# --------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "GoogleMeetAgent/1.0"

    # -- helpers -----------------------------------------------------------
    def log_message(self, format: str, *args) -> None:  # noqa: A002 - stdlib name
        print(f"{self.address_string()} - {format % args}")

    def send_json(self, payload: dict, status: int = 200, headers: dict | None = None) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def redirect(self, location: str, headers: dict | None = None) -> None:
        self.send_response(HTTPStatus.FOUND)
        self.send_header("Location", location)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()

    def read_json(self) -> dict:
        if "application/json" not in self.headers.get("Content-Type", ""):
            raise ValueError("Expected a JSON request.")
        length = int(self.headers.get("Content-Length") or 0)
        if length > 100_000:
            raise ValueError("Request is too large.")
        raw = self.rfile.read(length) if length else b"{}"
        data = json.loads(raw.decode("utf-8") or "{}")
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object.")
        return data

    def cookie(self, name: str) -> str | None:
        jar = SimpleCookie(self.headers.get("Cookie", ""))
        morsel = jar.get(name)
        return morsel.value if morsel else None

    def authenticated(self) -> bool:
        if not CONFIG.app_password:
            return True
        value = _verify(self.cookie("session"))
        if not value or not value.startswith("session:"):
            return False
        try:
            return int(value.split(":", 1)[1]) > int(time.time())
        except ValueError:
            return False

    def session_cookie_header(self, value: str, max_age: int) -> str:
        secure = (
            CONFIG.redirect_uri.startswith("https://")
            or self.headers.get("X-Forwarded-Proto") == "https"
        )
        parts = [
            f"session={value}",
            "Path=/",
            f"Max-Age={max_age}",
            "HttpOnly",
            "SameSite=Lax",
        ]
        if secure:
            parts.append("Secure")
        return "; ".join(parts)

    def require_auth(self) -> bool:
        if self.authenticated():
            return True
        self.send_json(
            {"error": "Enter the app password first."}, status=HTTPStatus.UNAUTHORIZED
        )
        return False

    # -- routes ------------------------------------------------------------
    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path in ("/", "/index.html"):
            page = (BASE_DIR / "public" / "index.html").read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)
            return

        if path == "/health":
            self.send_json(
                {
                    "ok": True,
                    "google_configured": CONFIG.google_configured,
                    "google_connected": google_connected(),
                }
            )
            return

        if path == "/api/status":
            self.send_json(
                {
                    "google_configured": CONFIG.google_configured,
                    "google_connected": google_connected(),
                    "password_required": bool(CONFIG.app_password),
                    "authenticated": self.authenticated(),
                    "timezone": CONFIG.timezone,
                }
            )
            return

        if path == "/auth/google":
            if not self.require_auth():
                return
            if not CONFIG.google_configured:
                self.send_json(
                    {
                        "error": "Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET first "
                        "(see README.md)."
                    },
                    status=HTTPStatus.BAD_REQUEST,
                )
                return
            query = urllib.parse.urlencode(
                {
                    "client_id": CONFIG.client_id,
                    "redirect_uri": CONFIG.redirect_uri,
                    "response_type": "code",
                    "scope": GOOGLE_SCOPE,
                    "access_type": "offline",
                    "prompt": "consent",
                    "state": make_oauth_state(),
                }
            )
            self.redirect(f"{GOOGLE_AUTH_URL}?{query}")
            return

        if path == "/oauth2callback":
            params = urllib.parse.parse_qs(parsed.query)
            if params.get("error"):
                self.redirect("/?error=" + urllib.parse.quote(params["error"][0]))
                return
            if not valid_oauth_state((params.get("state") or [None])[0]):
                self.redirect("/?error=" + urllib.parse.quote("Sign-in expired. Try connecting again."))
                return
            code = (params.get("code") or [""])[0]
            if not code:
                self.redirect("/?error=" + urllib.parse.quote("Google did not return a sign-in code."))
                return
            try:
                exchange_code_for_token(code)
            except Exception as error:  # surfaced to the user on the home page
                self.redirect("/?error=" + urllib.parse.quote(f"Google sign-in failed: {error}"))
                return
            self.redirect("/?connected=1")
            return

        self.send_json({"error": "Not found."}, status=HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        try:
            data = self.read_json()
        except (ValueError, json.JSONDecodeError) as error:
            self.send_json({"error": str(error)}, status=HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/login":
            if not CONFIG.app_password:
                self.send_json({"ok": True})
                return
            supplied = str(data.get("password") or "")
            if not hmac.compare_digest(supplied, CONFIG.app_password):
                self.send_json({"error": "Wrong password."}, status=HTTPStatus.UNAUTHORIZED)
                return
            cookie = self.session_cookie_header(make_session_cookie(), 7 * 24 * 60 * 60)
            self.send_json({"ok": True}, headers={"Set-Cookie": cookie})
            return

        if not self.require_auth():
            return

        try:
            if path == "/api/logout":
                cookie = self.session_cookie_header("", 0)
                self.send_json({"ok": True}, headers={"Set-Cookie": cookie})
            elif path == "/api/disconnect":
                CONFIG.token_file.unlink(missing_ok=True)
                self.send_json({"ok": True})
            elif path == "/api/command":
                meeting = parse_command(
                    str(data.get("command") or ""),
                    timezone=str(data.get("timezone") or CONFIG.timezone),
                )
                self.send_json({"meeting": create_google_meet_event(meeting)})
            elif path == "/api/meetings":
                meeting = meeting_from_form(data)
                self.send_json({"meeting": create_google_meet_event(meeting)})
            else:
                self.send_json({"error": "Not found."}, status=HTTPStatus.NOT_FOUND)
        except ValueError as error:
            self.send_json({"error": str(error)}, status=HTTPStatus.BAD_REQUEST)
        except PermissionError as error:
            self.send_json({"error": str(error)}, status=HTTPStatus.UNAUTHORIZED)
        except RuntimeError as error:
            self.send_json({"error": str(error)}, status=HTTPStatus.BAD_GATEWAY)


def main() -> None:
    server = ThreadingHTTPServer((CONFIG.host, CONFIG.port), Handler)
    print(f"Google Meet Agent running at http://{CONFIG.host}:{CONFIG.port}")
    if not CONFIG.google_configured:
        print("WARNING: GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET are not set yet (see README.md).")
    if not CONFIG.app_password:
        print("NOTE: APP_PASSWORD is not set. Set one before deploying publicly.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()

"""Small natural-language command parser for the Google Meet agent.

Supported examples:
  create a Google Meet now called Team Sync
  create an instant meeting for 45 minutes with ada@example.com
  schedule a meeting tomorrow at 3pm called Project Review
  schedule a meeting on Friday at 10:30am for 1 hour with ada@example.com
  schedule a meeting on 2026-12-15 at 14:30 titled Planning
  schedule a meeting on 15 December 2026 at 3:30pm
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
WEEKDAYS = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}
MONTHS = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}


@dataclass
class MeetingRequest:
    action: str  # "instant" or "schedule"
    title: str
    start: datetime
    end: datetime
    timezone: str
    attendees: list[str] = field(default_factory=list)
    description: str = ""

    def as_dict(self) -> dict:
        return {
            "action": self.action,
            "title": self.title,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "timezone": self.timezone,
            "attendees": self.attendees,
            "description": self.description,
        }


def _zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "Africa/Lagos")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("Africa/Lagos")


def _parse_duration_minutes(text: str, default: int = 30) -> int:
    lowered = text.lower()
    match = re.search(
        r"(?:for|duration(?:\s+of)?)\s+(\d+(?:\.\d+)?)\s*(hours?|hrs?|h|minutes?|mins?|m)\b",
        lowered,
    )
    if not match:
        match = re.search(r"\b(\d+(?:\.\d+)?)\s*-\s*(minute|min|hour)\b", lowered)
    if not match:
        return default
    value = float(match.group(1))
    unit = match.group(2)
    minutes = value * 60 if unit.startswith("h") else value
    minutes = int(round(minutes))
    if minutes < 5 or minutes > 24 * 60:
        raise ValueError("Meeting duration must be between 5 minutes and 24 hours.")
    return minutes


def _parse_title(text: str, action: str) -> str:
    quoted = re.search(r'["“](.+?)["”]', text)
    if quoted:
        return quoted.group(1).strip()

    stop = (
        r"(?=\s+(?:on|at|today|tomorrow|next|in\s+\d|for\s+\d|"
        r"with\s+[A-Za-z0-9._%+-]+@)|[.!?]*$)"
    )
    for keyword in ("called", "titled", "named", "title:", "about"):
        match = re.search(rf"\b{re.escape(keyword)}\s+(.+?){stop}", text, re.IGNORECASE)
        if match:
            title = match.group(1).strip(" .!?")
            # Remove a trailing attendee clause that was not caught above.
            title = re.split(r"\s+with\s+", title, flags=re.IGNORECASE)[0].strip()
            if title:
                return title[:200]
    return "Instant meeting" if action == "instant" else "Meeting"


def _parse_time_of_day(text: str) -> time | None:
    lowered = text.lower()
    if re.search(r"\bnoon\b", lowered):
        return time(12, 0)
    if re.search(r"\bmidnight\b", lowered):
        return time(0, 0)

    # 3pm, 3:30 pm, 3.30pm
    match = re.search(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)\b", lowered)
    if match:
        hour = int(match.group(1))
        minute = int(match.group(2) or 0)
        if hour < 1 or hour > 12 or minute > 59:
            raise ValueError("I could not understand that time. Try 3:30pm or 15:30.")
        if match.group(3) == "pm" and hour != 12:
            hour += 12
        if match.group(3) == "am" and hour == 12:
            hour = 0
        return time(hour, minute)

    # 14:30 (prefer a time introduced by "at", otherwise any HH:MM)
    match = re.search(r"\bat\s+(\d{1,2}):(\d{2})\b", lowered) or re.search(
        r"\b([01]?\d|2[0-3]):([0-5]\d)\b", lowered
    )
    if match:
        return time(int(match.group(1)), int(match.group(2)))

    # at 15 / at 3 (interpreted as 15:00 / 03:00; prefer am/pm for clarity)
    match = re.search(r"\bat\s+([01]?\d|2[0-3])\b(?!\s*(?:am|pm|:))", lowered)
    if match:
        return time(int(match.group(1)), 0)
    return None


def _parse_explicit_date(text: str, today: date) -> date | None:
    lowered = text.lower()

    match = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", lowered)
    if match:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))

    month_names = "|".join(sorted(MONTHS, key=len, reverse=True))
    match = re.search(
        rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({month_names})(?:\s+(\d{{4}}))?\b",
        lowered,
    )
    if match:
        year = int(match.group(3) or today.year)
        result = date(year, MONTHS[match.group(2)], int(match.group(1)))
        if not match.group(3) and result < today:
            result = date(year + 1, result.month, result.day)
        return result

    match = re.search(
        rf"\b({month_names})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(\d{{4}}))?\b",
        lowered,
    )
    if match:
        year = int(match.group(3) or today.year)
        result = date(year, MONTHS[match.group(1)], int(match.group(2)))
        if not match.group(3) and result < today:
            result = date(year + 1, result.month, result.day)
        return result
    return None


def parse_command(
    text: str,
    *,
    now: datetime | None = None,
    timezone: str = "Africa/Lagos",
) -> MeetingRequest:
    """Turn a plain-English command into a MeetingRequest.

    Raises ValueError with a user-friendly message when the command is
    missing a date/time or refers to a time in the past.
    """
    if not text or not text.strip():
        raise ValueError("Tell me what to create, for example: 'Create a Google Meet now'.")

    zone = _zone(timezone)
    tz_name = str(zone)
    current = now.astimezone(zone) if now else datetime.now(zone)
    lowered = text.lower()
    attendees = sorted(set(EMAIL_RE.findall(text)))
    duration = _parse_duration_minutes(text)

    instant_words = bool(
        re.search(r"\b(now|instant|instantly|immediately|right away)\b", lowered)
    )
    # Relative offsets: "in 2 hours", "in 3 days at 3pm"
    relative = re.search(r"\bin\s+(\d+)\s*(minutes?|mins?|hours?|hrs?|days?)\b", lowered)

    explicit_date = _parse_explicit_date(text, current.date())
    time_of_day = _parse_time_of_day(text)
    weekday_match = re.search(
        r"\b(next\s+)?(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
        lowered,
    )
    if instant_words and not (explicit_date or weekday_match or re.search(r"\btomorrow\b", lowered)):
        action = "instant"
        start = current.replace(second=0, microsecond=0)
    else:
        action = "schedule"
        if relative and relative.group(2).startswith(("minute", "min", "hour", "hr")) and not time_of_day:
            amount = int(relative.group(1))
            delta = (
                timedelta(minutes=amount)
                if relative.group(2).startswith(("minute", "min"))
                else timedelta(hours=amount)
            )
            start = (current + delta).replace(second=0, microsecond=0)
        else:
            if time_of_day is None:
                raise ValueError(
                    "What time should it start? For example: "
                    "'Schedule a meeting tomorrow at 3pm called Project Review'."
                )

            if explicit_date:
                meeting_date = explicit_date
            elif re.search(r"\btomorrow\b", lowered):
                meeting_date = current.date() + timedelta(days=1)
            elif re.search(r"\btoday\b", lowered):
                meeting_date = current.date()
            elif relative and relative.group(2).startswith("day"):
                meeting_date = current.date() + timedelta(days=int(relative.group(1)))
            elif weekday_match:
                target = WEEKDAYS[weekday_match.group(2)]
                days_ahead = (target - current.weekday()) % 7
                candidate = datetime.combine(current.date(), time_of_day, tzinfo=zone)
                if days_ahead == 0 and (weekday_match.group(1) or candidate <= current):
                    days_ahead = 7
                meeting_date = current.date() + timedelta(days=days_ahead)
            else:
                # A time with no date means today if it is still ahead,
                # otherwise tomorrow.
                candidate = datetime.combine(current.date(), time_of_day, tzinfo=zone)
                meeting_date = current.date() if candidate > current else current.date() + timedelta(days=1)

            start = datetime.combine(meeting_date, time_of_day, tzinfo=zone)

        if start <= current:
            raise ValueError(
                f"That time ({start.strftime('%d %b %Y, %I:%M %p %Z')}) is in the past. "
                "Please choose a future day and time."
            )

    title = _parse_title(text, action)
    return MeetingRequest(
        action=action,
        title=title,
        start=start,
        end=start + timedelta(minutes=duration),
        timezone=tz_name,
        attendees=attendees,
    )

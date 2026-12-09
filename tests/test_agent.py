import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from agent import parse_command
from app import build_event_payload, extract_meet_link, meeting_from_form

LAGOS = ZoneInfo("Africa/Lagos")
# Wednesday 9 December 2026, 5:00pm in Lagos.
NOW = datetime(2026, 12, 9, 17, 0, tzinfo=LAGOS)


class ParseCommandTests(unittest.TestCase):
    def test_instant_meet_now(self):
        meeting = parse_command("Create a Google Meet now called Team Sync", now=NOW)
        self.assertEqual(meeting.action, "instant")
        self.assertEqual(meeting.title, "Team Sync")
        self.assertEqual(meeting.start, NOW)
        self.assertEqual((meeting.end - meeting.start).total_seconds(), 30 * 60)

    def test_instant_with_duration_and_guest(self):
        meeting = parse_command(
            "Create an instant meeting for 45 minutes with ada@example.com", now=NOW
        )
        self.assertEqual(meeting.action, "instant")
        self.assertEqual(meeting.attendees, ["ada@example.com"])
        self.assertEqual((meeting.end - meeting.start).total_seconds(), 45 * 60)

    def test_schedule_tomorrow(self):
        meeting = parse_command(
            "Schedule a meeting tomorrow at 3pm called Project Review", now=NOW
        )
        self.assertEqual(meeting.action, "schedule")
        self.assertEqual(meeting.title, "Project Review")
        self.assertEqual(meeting.start, datetime(2026, 12, 10, 15, 0, tzinfo=LAGOS))

    def test_schedule_weekday(self):
        meeting = parse_command(
            "Schedule a meeting on Friday at 10:30am for 1 hour", now=NOW
        )
        self.assertEqual(meeting.start, datetime(2026, 12, 11, 10, 30, tzinfo=LAGOS))
        self.assertEqual((meeting.end - meeting.start).total_seconds(), 60 * 60)

    def test_schedule_iso_date(self):
        meeting = parse_command(
            "Schedule a meeting on 2026-12-15 at 14:30 titled Planning", now=NOW
        )
        self.assertEqual(meeting.title, "Planning")
        self.assertEqual(meeting.start, datetime(2026, 12, 15, 14, 30, tzinfo=LAGOS))

    def test_schedule_long_date(self):
        meeting = parse_command(
            "Schedule a meeting on 15 December 2026 at 3:30pm", now=NOW
        )
        self.assertEqual(meeting.start, datetime(2026, 12, 15, 15, 30, tzinfo=LAGOS))

    def test_time_only_rolls_to_tomorrow_when_past(self):
        meeting = parse_command("Schedule a meeting at 9am", now=NOW)
        self.assertEqual(meeting.start, datetime(2026, 12, 10, 9, 0, tzinfo=LAGOS))

    def test_schedule_without_time_asks_for_time(self):
        with self.assertRaisesRegex(ValueError, "What time"):
            parse_command("Schedule a meeting tomorrow", now=NOW)

    def test_past_time_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "in the past"):
            parse_command("Schedule a meeting today at 9am", now=NOW)


class EventPayloadTests(unittest.TestCase):
    def test_payload_requests_meet_conference(self):
        meeting = parse_command(
            "Schedule a meeting tomorrow at 3pm called Review with ada@example.com",
            now=NOW,
        )
        payload = build_event_payload(meeting)
        self.assertEqual(payload["summary"], "Review")
        self.assertEqual(payload["attendees"], [{"email": "ada@example.com"}])
        create_request = payload["conferenceData"]["createRequest"]
        self.assertEqual(
            create_request["conferenceSolutionKey"], {"type": "hangoutsMeet"}
        )
        self.assertTrue(create_request["requestId"])

    def test_extract_meet_link(self):
        self.assertEqual(
            extract_meet_link({"hangoutLink": "https://meet.google.com/abc-defg-hij"}),
            "https://meet.google.com/abc-defg-hij",
        )
        event = {
            "conferenceData": {
                "entryPoints": [
                    {"entryPointType": "video", "uri": "https://meet.google.com/xyz"}
                ]
            }
        }
        self.assertEqual(extract_meet_link(event), "https://meet.google.com/xyz")

    def test_form_schedule(self):
        meeting = meeting_from_form(
            {
                "mode": "schedule",
                "title": "Planning",
                "date": "2999-01-15",
                "time": "14:30",
                "duration_minutes": 45,
                "attendees": "ada@example.com, bola@example.com",
                "timezone": "Africa/Lagos",
            }
        )
        self.assertEqual(meeting.title, "Planning")
        self.assertEqual(meeting.attendees, ["ada@example.com", "bola@example.com"])
        self.assertEqual((meeting.end - meeting.start).total_seconds(), 45 * 60)


if __name__ == "__main__":
    unittest.main()

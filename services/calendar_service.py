import calendar as cal_module
import re
from datetime import datetime, date, timedelta, timezone
from models.types import Meeting


def _is_self_email(email: str, self_pattern: str = "") -> bool:
    """Check if an email belongs to the user (including +1 aliases)."""
    local = email.split("@")[0].lower()
    base = local.split("+")[0]
    return base == self_pattern.lower()


def fetch_events(service, start_date: date, end_date: date, self_pattern: str = "") -> list[Meeting]:
    """Fetch all calendar events for a date range, excluding self-only meetings.

    Args:
        start_date: inclusive start date
        end_date: inclusive end date
    """
    time_min = f"{start_date.isoformat()}T00:00:00Z"
    # end_date is inclusive, so add 1 day for the exclusive API boundary
    next_day = end_date + timedelta(days=1)
    time_max = f"{next_day.isoformat()}T00:00:00Z"

    meetings = []
    page_token = None

    while True:
        events_result = service.events().list(
            calendarId="primary",
            timeMin=time_min,
            timeMax=time_max,
            singleEvents=True,
            orderBy="startTime",
            maxResults=2500,
            pageToken=page_token,
        ).execute()

        for event in events_result.get("items", []):
            start_raw = event["start"].get("dateTime", event["start"].get("date"))
            end_raw = event["end"].get("dateTime", event["end"].get("date"))

            start = _parse_datetime(start_raw)
            end = _parse_datetime(end_raw)

            attendees = []
            for a in event.get("attendees", []):
                email = a.get("email", "")
                if _is_self_email(email, self_pattern):
                    continue
                attendees.append({
                    "email": email,
                    "name": a.get("displayName", a.get("email", "")),
                })

            # Skip meetings where there are no other attendees (solo events)
            if not attendees:
                continue

            organizer = event.get("organizer", {})
            organizer_str = organizer.get("displayName", organizer.get("email", ""))

            meetings.append(Meeting(
                event_id=event["id"],
                title=event.get("summary", "(No title)"),
                description=event.get("description"),
                start=start,
                end=end,
                attendees=attendees,
                organizer=organizer_str,
            ))

        page_token = events_result.get("nextPageToken")
        if not page_token:
            break

    return meetings


def _parse_datetime(dt_string: str) -> datetime:
    """Parse a datetime string from Google Calendar API."""
    if len(dt_string) == 10:
        return datetime.strptime(dt_string, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return datetime.fromisoformat(dt_string)

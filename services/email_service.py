import base64
import email as email_lib
from collections import defaultdict
from datetime import date, timedelta
from models.types import Meeting

# Company domains — set by caller or from config
_company_domains: set[str] = set()


def init_email_company_domains(domains: list[str]) -> None:
    """Set company domains so email search can filter out internal attendees."""
    global _company_domains
    _company_domains = set(d.lower() for d in domains)


def search_engagement_emails(
    service,
    engagements: dict[str, list[Meeting]],
    start_date: date,
    end_date: date,
) -> dict[str, list[str]]:
    """Search Gmail for emails related to each engagement group.

    Only searches by external attendee emails (non-company-domain) to avoid
    pulling in unrelated emails via shared internal colleagues.

    Args:
        engagements: {entity_name: [meetings]} - meetings grouped by engagement
        start_date: inclusive start date
        end_date: inclusive end date

    Returns:
        {entity_name: [email_content_strings]}
    """
    after = start_date.strftime("%Y/%m/%d")
    next_day = end_date + timedelta(days=1)
    before = next_day.strftime("%Y/%m/%d")

    results = {}

    for entity_name, meetings in engagements.items():
        # Only collect EXTERNAL attendee emails — skip company-domain emails
        # to avoid pulling in unrelated threads via shared internal colleagues
        attendee_emails = set()
        meeting_titles = set()
        for m in meetings:
            for a in m.attendees:
                addr = a.get("email", "")
                if addr and "@" in addr:
                    domain = addr.split("@")[1].lower()
                    if domain not in _company_domains:
                        attendee_emails.add(addr)
            if m.title and m.title != "(No title)":
                meeting_titles.add(m.title)

        if not attendee_emails:
            continue

        emails = _search_by_attendees(service, attendee_emails, after, before)

        # Also search by meeting titles for additional context
        for title in meeting_titles:
            title_emails = _search_by_subject(service, title, after, before)
            emails.extend(title_emails)

        # Deduplicate by message ID
        seen_ids = set()
        unique_emails = []
        for e in emails:
            if e["id"] not in seen_ids:
                seen_ids.add(e["id"])
                unique_emails.append(e["content"])

        if unique_emails:
            results[entity_name] = unique_emails[:10]  # Cap at 10 emails per engagement

    return results


def _search_by_attendees(service, emails: set[str], after: str, before: str) -> list[dict]:
    """Search for emails involving any of the given email addresses."""
    all_results = []

    for addr in emails:
        if not addr:
            continue
        # Search for emails from or to this person
        query = f"(from:{addr} OR to:{addr}) after:{after} before:{before}"
        try:
            result = service.users().messages().list(
                userId="me",
                q=query,
                maxResults=10,
            ).execute()

            for msg_info in result.get("messages", [])[:5]:
                content = _get_message_content(service, msg_info["id"])
                if content:
                    all_results.append({"id": msg_info["id"], "content": content})

        except Exception as e:
            print(f"  Warning: Email search failed for {addr}: {e}")

    return all_results


def _search_by_subject(service, title: str, after: str, before: str) -> list[dict]:
    """Search for emails by subject."""
    clean_title = "".join(c for c in title if c.isalnum() or c.isspace()).strip()
    if not clean_title:
        return []

    query = f"subject:({clean_title}) after:{after} before:{before}"
    results = []

    try:
        result = service.users().messages().list(
            userId="me",
            q=query,
            maxResults=5,
        ).execute()

        for msg_info in result.get("messages", [])[:3]:
            content = _get_message_content(service, msg_info["id"])
            if content:
                results.append({"id": msg_info["id"], "content": content})

    except Exception as e:
        print(f"  Warning: Email search failed for '{title}': {e}")

    return results


def _get_message_content(service, message_id: str) -> str | None:
    """Get full email content (headers + body text)."""
    try:
        msg = service.users().messages().get(
            userId="me",
            id=message_id,
            format="full",
        ).execute()

        headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
        subject = headers.get("Subject", "")
        sender = headers.get("From", "")
        date = headers.get("Date", "")

        body = _extract_body(msg.get("payload", {}))
        # Truncate very long emails
        if body and len(body) > 3000:
            body = body[:3000] + "..."

        if body:
            return f"Date: {date}\nFrom: {sender}\nSubject: {subject}\n\n{body}"

        # Fallback to snippet
        snippet = msg.get("snippet", "")
        if snippet:
            return f"Date: {date}\nFrom: {sender}\nSubject: {subject}\n\n{snippet}"

    except Exception:
        pass

    return None


def _extract_body(payload: dict) -> str | None:
    """Extract plain text body from email payload."""
    mime_type = payload.get("mimeType", "")

    # Direct text/plain part
    if mime_type == "text/plain":
        data = payload.get("body", {}).get("data")
        if data:
            return base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")

    # Multipart: recurse to find text/plain
    parts = payload.get("parts", [])
    for part in parts:
        if part.get("mimeType") == "text/plain":
            data = part.get("body", {}).get("data")
            if data:
                return base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")

    # Second pass: try text/html as fallback, strip tags
    for part in parts:
        if part.get("mimeType") == "text/html":
            data = part.get("body", {}).get("data")
            if data:
                html = base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")
                # Basic HTML stripping
                import re
                text = re.sub(r"<[^>]+>", " ", html)
                text = re.sub(r"\s+", " ", text).strip()
                return text[:3000] if text else None

    # Nested multipart
    for part in parts:
        result = _extract_body(part)
        if result:
            return result

    return None

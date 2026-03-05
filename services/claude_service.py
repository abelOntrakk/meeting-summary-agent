import json
import time
from collections import defaultdict
import anthropic
from models.types import Meeting, MeetingNote, EngagementSummary

CATEGORIES = [
    "1:1",
    "Team Sync",
    "External Meeting",
    "Fundraising",
    "Interview",
    "Project Meeting",
    "All-Hands",
    "Social/Offsite",
    "Other",
]

BATCH_SIZE = 30

# Module-level config, set by init_company_context()
_company_domains: set[str] = set()
_company_name: str = ""


def init_company_context(company_name: str, company_domains: list[str]) -> None:
    """Initialize company context from config. Call once at startup."""
    global _company_domains, _company_name
    _company_name = company_name
    _company_domains = set(company_domains)


def categorize_meetings(
    client: anthropic.Anthropic,
    meetings: list[Meeting],
    model: str,
) -> list[Meeting]:
    """Categorize meetings using Claude."""
    for i in range(0, len(meetings), BATCH_SIZE):
        batch = meetings[i : i + BATCH_SIZE]
        _categorize_batch(client, batch, model)
    return meetings


def _categorize_batch(
    client: anthropic.Anthropic,
    batch: list[Meeting],
    model: str,
) -> None:
    """Categorize a batch of meetings."""
    meetings_data = []
    for m in batch:
        entry = {
            "event_id": m.event_id,
            "title": m.title,
            "description": (m.description or "")[:500],
            "num_attendees": len(m.attendees),
            "organizer": m.organizer,
            "attendee_emails": [a.get("email", "") for a in m.attendees[:5]],
        }
        meetings_data.append(entry)

    prompt = f"""Categorize each meeting into exactly one of these categories:
{json.dumps(CATEGORIES)}

Important guidance:
- "Fundraising": meetings with VCs, investors, accelerators (e.g., Antler, Y Combinator, Sequoia, a16z, etc.), pitch practice, fundraising strategy, cap table discussions
- "1:1": meetings with exactly 1 other person that appear to be regular check-ins
- "Team Sync": recurring team standups, sprint reviews, retros, team meetings
- "External Meeting": meetings with people from other companies (check email domains) that aren't fundraising
- "Interview": candidate interviews, hiring-related meetings
- "Project Meeting": meetings focused on specific projects or workstreams
- "All-Hands": company-wide or department-wide meetings
- "Social/Offsite": social events, team outings, lunches, offsites

The user's own company is {_company_name} (domains: {', '.join(_company_domains)}).
Look at attendee email domains, meeting titles, and descriptions to make the best categorization.

Meetings to categorize:
{json.dumps(meetings_data, indent=2)}

Return ONLY a JSON object mapping event_id to category. Example:
{{"abc123": "Fundraising", "def456": "Team Sync"}}"""

    for attempt in range(3):
        try:
            response = client.messages.create(
                model=model,
                max_tokens=2048,
                messages=[{"role": "user", "content": prompt}],
            )
            text = response.content[0].text.strip()

            if "```" in text:
                text = text.split("```")[1]
                if text.startswith("json"):
                    text = text[4:]
                text = text.strip()

            categories = json.loads(text)

            for m in batch:
                m.category = categories.get(m.event_id, "Other")
            return

        except (json.JSONDecodeError, anthropic.RateLimitError) as e:
            if attempt < 2:
                time.sleep(2 ** attempt)
                continue
            for m in batch:
                m.category = "Other"


def group_into_engagements(meetings: list[Meeting]) -> dict[str, list[Meeting]]:
    """Group meetings by external organization/person.

    Meetings with attendees from the same external company domain are grouped.
    Meetings with only generic-domain attendees (gmail, etc.) are kept separate.
    Display names are human-readable (meeting title or attendee names).
    """
    GENERIC_DOMAINS = {"gmail.com", "googlemail.com", "yahoo.com", "hotmail.com",
                       "outlook.com", "icloud.com", "me.com"}

    # First pass: group by domain key
    domain_groups: dict[str, list[Meeting]] = {}

    for m in meetings:
        external_domains = set()
        for a in m.attendees:
            email = a.get("email", "")
            if "@" in email:
                domain = email.split("@")[1].lower()
                if domain not in GENERIC_DOMAINS and domain not in _company_domains:
                    external_domains.add(domain)

        if external_domains:
            domain_key = sorted(external_domains)[0]
        else:
            # Use meeting title as unique key for generic-domain meetings
            domain_key = f"_title_{m.title}"

        if domain_key in domain_groups:
            domain_groups[domain_key].append(m)
        else:
            domain_groups[domain_key] = [m]

    # Second pass: assign human-readable display names
    named_groups: dict[str, list[Meeting]] = {}
    for domain_key, group_meetings in domain_groups.items():
        display_name = _get_display_name(domain_key, group_meetings, GENERIC_DOMAINS)
        named_groups[display_name] = group_meetings

    return named_groups


def _get_display_name(domain_key: str, meetings: list[Meeting], generic_domains: set) -> str:
    """Get a human-readable display name for an engagement group."""
    # For title-keyed groups (generic domain attendees), use the title
    if domain_key.startswith("_title_"):
        return domain_key[7:]

    # For domain-keyed groups, check if the company name appears in any meeting title
    company = domain_key.split(".")[0].title()

    for m in meetings:
        if company.lower() in m.title.lower():
            return company

    # If multiple meetings, use the company name
    if len(meetings) > 1:
        return company

    # For single meetings, use the meeting title (more descriptive)
    return meetings[0].title


def _derive_entity_name(meeting: Meeting, generic_domains: set) -> str:
    """Derive a readable entity name for a meeting."""
    # Try to extract a company/org name from attendee domains
    external_domains = set()
    for a in meeting.attendees:
        email = a.get("email", "")
        if "@" in email:
            domain = email.split("@")[1].lower()
            if domain not in generic_domains and domain not in _company_domains:
                external_domains.add(domain)

    # If there's a distinctive external domain, use it
    if external_domains:
        primary = sorted(external_domains)[0]
        company = primary.split(".")[0].title()
        # If meeting title contains this company name, use the title instead
        if company.lower() in meeting.title.lower():
            return meeting.title
        return company

    # For internal or generic-domain meetings, use attendee names
    attendee_names = [a.get("name", "") for a in meeting.attendees if a.get("name")]
    if len(attendee_names) == 1:
        return attendee_names[0]
    if len(attendee_names) <= 3:
        return " & ".join(attendee_names)

    # Fallback to meeting title
    return meeting.title


def summarize_engagements(
    client: anthropic.Anthropic,
    engagements: dict[str, list[Meeting]],
    email_context: dict[str, list[str]],
    note_summaries: dict[str, str],
    model: str,
    corrections: list[dict] | None = None,
    learned_rules: list[str] | None = None,
) -> list[EngagementSummary]:
    """Summarize each engagement (meetings + emails + notes combined)."""
    summaries = []
    corrections = corrections or []
    learned_rules = learned_rules or []

    for entity_name, meetings in engagements.items():
        category = meetings[0].category or "Other"
        emails = email_context.get(entity_name, [])

        # Collect unique attendee names/emails for this engagement
        engagement_attendees = set()
        for m in meetings:
            for a in m.attendees:
                name = a.get("name", "")
                email = a.get("email", "")
                engagement_attendees.add(f"{name} ({email})" if name else email)

        meeting_details = []
        for m in meetings:
            detail = f"- {m.title} ({m.start.strftime('%b %d, %I:%M %p')})"
            if m.event_id in note_summaries:
                detail += f"\n  Meeting notes: {note_summaries[m.event_id]}"
            meeting_details.append(detail)

        # Find relevant corrections for this engagement
        relevant = [c for c in corrections
                    if c.get("section", "").lower() in entity_name.lower()
                    or entity_name.lower() in c.get("section", "").lower()]

        engagement = EngagementSummary(
            entity_name=entity_name,
            category=category,
            meetings=meetings,
            email_snippets=emails,
        )

        engagement.summary = _summarize_engagement(
            client, entity_name, meeting_details, emails, model, relevant, learned_rules,
            attendee_names=engagement_attendees,
        )
        summaries.append(engagement)

    return summaries


def _summarize_engagement(
    client: anthropic.Anthropic,
    entity_name: str,
    meeting_details: list[str],
    emails: list[str],
    model: str,
    corrections: list[dict] | None = None,
    learned_rules: list[str] | None = None,
    attendee_names: set[str] | None = None,
) -> str | None:
    """Generate a narrative summary of an engagement."""
    meetings_text = "\n".join(meeting_details)

    emails_text = ""
    if emails:
        combined = "\n---\n".join(emails)
        if len(combined) > 15000:
            combined = combined[:15000] + "\n...(truncated)"
        emails_text = f"\n\nRelated email correspondence:\n{combined}"

    corrections_text = ""
    if corrections:
        items = []
        for c in corrections:
            items.append(f"- [{c.get('issue_type', 'Issue')}] {c.get('correction', '')}")
        corrections_text = "\n\nIMPORTANT — User feedback from previous summaries (apply these corrections):\n" + "\n".join(items)

    rules_text = ""
    if learned_rules:
        rules_text = "\n\nRules learned from past feedback (always follow these):\n" + "\n".join(
            f"- {r}" for r in learned_rules
        )

    attendees_text = ""
    if attendee_names:
        attendees_text = f"\n\nAttendees in this engagement: {', '.join(sorted(attendee_names))}"

    prompt = f"""Summarize this engagement with "{entity_name}" into a concise narrative of 3-5 sentences.
    Only include information explicitly present in the meeting notes and email context provided below. Never infer, assume, or add details about what was discussed, who attended, or what companies people work for unless directly stated in the source material.
    When no meeting notes or email context exist, write exactly one short sentence stating this fact (e.g., "No meeting notes are available."). Do not apologize, explain, or add filler phrases like "Based on the available information" or "is not available in the provided materials."
    Cover: key topics discussed, important decisions or outcomes, and current status or next steps if apparent.

Context: The user works at {_company_name}. Do NOT describe what {_company_name} does — the user knows.
Focus on what was discussed with {entity_name} and what the outcomes/next steps are. Do not write paragraphs acknowledging that information is missing.
IMPORTANT: This engagement only involves the attendees listed below. Only use emails that are directly relevant to these specific people. Do not attribute information about other people with similar names — treat each person as distinct.
{attendees_text}
{rules_text}
{corrections_text}

Meetings:
{meetings_text}
{emails_text}

Write in third person, professional tone. Focus on substance, not logistics."""

    for attempt in range(3):
        try:
            response = client.messages.create(
                model=model,
                max_tokens=512,
                messages=[{"role": "user", "content": prompt}],
            )
            return response.content[0].text.strip()
        except anthropic.RateLimitError:
            if attempt < 2:
                time.sleep(2 ** attempt)
                continue
    return None


def extract_rules_from_corrections(
    client: anthropic.Anthropic,
    corrections: list[dict],
    existing_rules: list[str],
    model: str,
) -> list[str]:
    """Extract general rules from specific corrections.

    Takes user corrections like "You said Sarah referred me but it was Hannah"
    and extracts reusable rules like "Don't assume the email sender performed
    the action — check who is explicitly mentioned as the actor."

    Returns a list of new rules (not already in existing_rules).
    """
    if not corrections:
        return []

    corrections_text = "\n".join(
        f"- Section: {c.get('section', '?')} | Issue: {c.get('issue_type', '?')} | "
        f"Correction: {c.get('correction', '')}"
        for c in corrections
    )

    existing_text = ""
    if existing_rules:
        existing_text = "\n\nExisting rules (do NOT duplicate these):\n" + "\n".join(
            f"- {r}" for r in existing_rules
        )

    prompt = f"""You are analyzing user corrections to meeting summaries to extract general rules that prevent similar mistakes in future summaries.

User corrections:
{corrections_text}
{existing_text}

For each correction, determine if there is a general pattern or rule that would prevent this class of mistake in the future. Not every correction needs a rule — some are just factual fixes specific to one situation.

Extract only rules that are:
1. General enough to apply across different meetings/contexts
2. Actionable — they tell the summarizer what to do or avoid
3. Not already covered by the existing rules

Return ONLY the new rules, one per line, starting with "- ". If no new rules are needed, return "NONE".

Examples of good rules:
- When multiple people are on an email thread, identify who explicitly performed each action rather than assuming the sender did everything
- Do not describe what the user's own company does — they already know
- When a meeting title contains a company name, verify the attendee domains match before attributing the meeting to that company"""

    try:
        response = client.messages.create(
            model=model,
            max_tokens=512,
            messages=[{"role": "user", "content": prompt}],
        )
        text = response.content[0].text.strip()

        if text == "NONE":
            return []

        new_rules = []
        for line in text.split("\n"):
            line = line.strip()
            if line.startswith("- "):
                rule = line[2:].strip()
                # Skip if it's too similar to an existing rule
                if rule and not any(rule.lower() in er.lower() or er.lower() in rule.lower()
                                   for er in existing_rules):
                    new_rules.append(rule)
        return new_rules

    except Exception:
        return []


def summarize_notes(
    client: anthropic.Anthropic,
    notes: list[MeetingNote],
    model: str,
) -> list[MeetingNote]:
    """Summarize each meeting note using Claude."""
    for note in notes:
        if not note.content.strip():
            continue
        note.summary = _summarize_single_note(client, note, model)
    return notes


def _summarize_single_note(
    client: anthropic.Anthropic,
    note: MeetingNote,
    model: str,
) -> str | None:
    """Summarize a single meeting note."""
    content = note.content[:50000]

    prompt = f"""Summarize these meeting notes in 3-5 concise sentences. Focus on key decisions, action items, and important discussion points.
Do NOT describe what {_company_name} does — the reader already knows.

Meeting note title: {note.file_name}

Content:
{content}"""

    for attempt in range(3):
        try:
            response = client.messages.create(
                model=model,
                max_tokens=512,
                messages=[{"role": "user", "content": prompt}],
            )
            return response.content[0].text.strip()
        except anthropic.RateLimitError:
            if attempt < 2:
                time.sleep(2 ** attempt)
                continue
    return None

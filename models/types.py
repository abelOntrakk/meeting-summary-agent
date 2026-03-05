from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class Meeting:
    event_id: str
    title: str
    start: datetime
    end: datetime
    attendees: list[dict]  # [{"email": ..., "name": ...}, ...]
    organizer: str
    description: Optional[str] = None
    category: Optional[str] = None
    matched_note: Optional["MeetingNote"] = None


@dataclass
class MeetingNote:
    file_id: str
    file_name: str
    content: str
    summary: Optional[str] = None


@dataclass
class EngagementSummary:
    """Summary of an engagement (group of meetings + emails with same entity)."""
    entity_name: str  # e.g., "Antler", "Kati @ Acme Corp"
    category: str
    meetings: list[Meeting]
    email_snippets: list[str]  # raw email content for summarization
    summary: Optional[str] = None  # Claude-generated narrative
    feedback_url: Optional[str] = None  # Pre-filled Google Form URL

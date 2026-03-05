import re
import difflib
from datetime import datetime
from dateutil import parser as date_parser
from models.types import Meeting, MeetingNote

STOP_WORDS = {
    "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for",
    "of", "with", "by", "from", "is", "are", "was", "were", "be", "been",
    "meeting", "notes", "note", "agenda", "minutes",
}

DATE_PATTERNS = [
    r"(\d{4}-\d{2}-\d{2})",
    r"(\d{2}-\d{2}-\d{4})",
    r"(\d{2}/\d{2}/\d{4})",
    r"((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\s+\d{1,2}(?:\s*,?\s*\d{4})?)",
]


def match_notes_to_meetings(
    meetings: list[Meeting],
    notes: list[MeetingNote],
    debug: bool = False,
) -> list[Meeting]:
    """Match Drive notes to calendar meetings using multi-signal scoring."""
    if not notes:
        return meetings

    scores = []
    for meeting in meetings:
        for note in notes:
            score = _compute_match_score(meeting, note, debug=debug)
            if debug:
                print(f"    [{score:.3f}] '{meeting.title}' <-> '{note.file_name}'")
            if score >= 0.30:
                scores.append((meeting, note, score))

    scores.sort(key=lambda x: x[2], reverse=True)

    matched_meetings = set()
    matched_notes = set()

    for meeting, note, score in scores:
        if meeting.event_id in matched_meetings or note.file_id in matched_notes:
            continue
        meeting.matched_note = note
        matched_meetings.add(meeting.event_id)
        matched_notes.add(note.file_id)
        if debug:
            print(f"    MATCHED: '{meeting.title}' <-> '{note.file_name}' (score={score:.3f})")

    return meetings


def _compute_match_score(meeting: Meeting, note: MeetingNote, debug: bool = False) -> float:
    date_score = _date_score(meeting, note.file_name)
    title_score = _title_similarity(meeting.title, note.file_name)
    name_score = _attendee_name_score(meeting, note.file_name)
    keyword_score = _keyword_overlap(meeting.title, note.content)

    # Use whichever is higher: title similarity or attendee name match
    best_name_signal = max(title_score, name_score)

    total = 0.4 * date_score + 0.4 * best_name_signal + 0.2 * keyword_score

    if debug and total > 0.2:
        print(f"      date={date_score:.2f} title={title_score:.2f} name={name_score:.2f} kw={keyword_score:.2f} → {total:.3f}")

    return total


def _date_score(meeting: Meeting, filename: str) -> float:
    """Check if the note filename contains the meeting date."""
    meeting_date = meeting.start.date()

    for pattern in DATE_PATTERNS:
        matches = re.findall(pattern, filename, re.IGNORECASE)
        for match in matches:
            try:
                parsed = date_parser.parse(match, fuzzy=True).date()
                if parsed == meeting_date:
                    return 1.0
            except (ValueError, OverflowError):
                continue

    return 0.0


# User's own first name — used for note matching (notes often use "Alice x Bob")
_self_first_name: str = ""


def init_self_name(name: str) -> None:
    """Set the user's first name for note matching."""
    global _self_first_name
    _self_first_name = name.split()[0].lower() if name else ""


def _attendee_name_score(meeting: Meeting, filename: str) -> float:
    """Check if the note filename contains attendee first names.

    Handles cases like note "Alice x Bob" matching meeting with attendee "Alice Smith".
    The user's own name (e.g. "Bob") is treated as a match since notes often include it.
    """
    clean_filename = re.sub(r"[\d\-/_.]+", " ", filename).strip()
    clean_filename = re.sub(r"\.(txt|md|doc|docx|gdoc)$", "", clean_filename, flags=re.IGNORECASE).strip()
    clean_filename = _normalize_separators(clean_filename.lower())

    if not clean_filename:
        return 0.0

    # Extract name parts from the filename (split by separator "x")
    filename_names = {n.strip() for n in clean_filename.split(" x ") if n.strip()}

    if not filename_names:
        return 0.0

    # Collect first names from attendees
    attendee_first_names = set()
    for a in meeting.attendees:
        name = a.get("name", "").strip()
        if name:
            first_name = name.split()[0].lower()
            attendee_first_names.add(first_name)

    # Also include the user's own first name (filtered from attendees but appears in notes)
    if _self_first_name:
        attendee_first_names.add(_self_first_name)

    # Also extract first names from the meeting title (catches user's name even if
    # filtered from attendees, e.g. "Alice Smith and Bob Jones" → {"alice", "bob"})
    norm_title = _normalize_separators(meeting.title.lower())
    for part in norm_title.split(" x "):
        part = part.strip()
        if part:
            first_name = part.split()[0]
            attendee_first_names.add(first_name)

    if not attendee_first_names:
        return 0.0

    # Check how many filename name parts match attendee first names
    matched = sum(1 for fn in filename_names if fn in attendee_first_names)

    if matched == 0:
        return 0.0

    # Score based on proportion of filename names that matched
    return matched / len(filename_names)


def _normalize_separators(text: str) -> str:
    """Normalize common meeting title separators (x, <>, /, &, vs) to a standard form."""
    # Replace common 1:1 separators with " x "
    text = re.sub(r"\s*<>\s*", " x ", text)
    text = re.sub(r"\s*/\s*", " x ", text)
    text = re.sub(r"\s+and\s+", " x ", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*&\s*", " x ", text)
    text = re.sub(r"\s+vs\.?\s+", " x ", text, flags=re.IGNORECASE)
    return text


def _title_similarity(meeting_title: str, filename: str) -> float:
    """Compute title similarity between meeting and note filename."""
    clean_filename = re.sub(r"[\d\-/_.]+", " ", filename).strip()
    clean_filename = re.sub(r"\.(txt|md|doc|docx|gdoc)$", "", clean_filename, flags=re.IGNORECASE).strip()

    if not clean_filename or not meeting_title:
        return 0.0

    # Normalize separators so "Alice <> Bob" matches "Alice x Bob"
    norm_title = _normalize_separators(meeting_title.lower())
    norm_filename = _normalize_separators(clean_filename.lower())

    return difflib.SequenceMatcher(
        None,
        norm_title,
        norm_filename,
    ).ratio()


def _keyword_overlap(title: str, content: str) -> float:
    """Compute keyword overlap between meeting title and note content."""
    title_words = _tokenize(title)
    content_words = _tokenize(content[:5000])

    if not title_words or not content_words:
        return 0.0

    intersection = title_words & content_words
    union = title_words | content_words

    return len(intersection) / len(union) if union else 0.0


def _tokenize(text: str) -> set[str]:
    words = set(re.findall(r"\b\w+\b", text.lower()))
    return words - STOP_WORDS

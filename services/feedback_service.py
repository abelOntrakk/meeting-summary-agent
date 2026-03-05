"""Read user feedback/corrections from a Google Sheet linked to a Google Form."""

import os
from urllib.parse import quote

PROMPT_CONTEXT_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "prompt_context.md")


def fetch_corrections(service, sheet_id: str) -> list[dict]:
    """Fetch all corrections from the feedback Google Sheet.

    Expected columns (from the Google Form):
      A: Timestamp
      B: Month (e.g., "February 2026")
      C: Section (engagement name)
      D: Issue type
      E: Correction (what's wrong / what it should say)
      F: Email Content (pre-filled summary, for reference only)

    Returns a list of dicts with keys: month, section, issue_type, correction.
    """
    if not sheet_id:
        return []

    try:
        result = service.spreadsheets().values().get(
            spreadsheetId=sheet_id,
            range="A2:F1000",  # skip header row
        ).execute()

        rows = result.get("values", [])
        corrections = []
        for row in rows:
            if len(row) < 5:
                continue
            corrections.append({
                "timestamp": row[0],
                "month": row[1],
                "section": row[2],
                "issue_type": row[3],
                "correction": row[4],
                # row[5] is the email content / summary text (for reference only)
            })
        return corrections

    except Exception as e:
        print(f"  Warning: Could not read feedback sheet: {e}")
        return []


def get_relevant_corrections(corrections: list[dict], entity_name: str = "") -> list[dict]:
    """Filter corrections relevant to a specific engagement or general ones."""
    relevant = []
    for c in corrections:
        section = c.get("section", "").lower()
        # Match if correction is for this specific section or is a general correction
        if not entity_name or section in entity_name.lower() or entity_name.lower() in section:
            relevant.append(c)
    return relevant


def load_prompt_context() -> tuple[str, list[str]]:
    """Load the prompt_context.md file.

    Returns (full_text, list_of_rules).
    """
    if not os.path.exists(PROMPT_CONTEXT_PATH):
        return "", []

    with open(PROMPT_CONTEXT_PATH) as f:
        text = f.read().strip()

    rules = []
    for line in text.split("\n"):
        line = line.strip()
        if line.startswith("- "):
            rules.append(line[2:].strip())
    return text, rules


def save_new_rules(new_rules: list[str]) -> None:
    """Append new rules to prompt_context.md."""
    if not new_rules:
        return

    # Create file with header if it doesn't exist
    if not os.path.exists(PROMPT_CONTEXT_PATH):
        with open(PROMPT_CONTEXT_PATH, "w") as f:
            f.write("# Learned Rules\n")
            f.write("# Auto-generated from user feedback. These rules are injected into all summarization prompts.\n\n")

    with open(PROMPT_CONTEXT_PATH, "a") as f:
        for rule in new_rules:
            f.write(f"- {rule}\n")

    print(f"  Saved {len(new_rules)} new rules to prompt_context.md")


def build_feedback_url(form_url_template: str, month_str: str, section: str, summary: str = "") -> str:
    """Build a pre-filled Google Form URL for a specific section.

    Args:
        form_url_template: URL template with {month}, {section}, and {summary} placeholders
        month_str: e.g., "February 2026"
        section: engagement/section name
        summary: the generated summary text to pre-fill
    """
    if not form_url_template:
        return ""
    return form_url_template.format(
        month=quote(month_str),
        section=quote(section),
        summary=quote(summary or ""),
    )

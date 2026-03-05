# Weekly Meeting Summary Agent

A CLI tool that generates a weekly meeting summary email by pulling data from Google Calendar, Drive, and Gmail, then using Claude to categorize, summarize, and present everything in a formatted HTML email.

## How to Run

```bash
# Activate the virtual environment first
source venv/bin/activate

# Generate summary for last week
python3 main.py --last-week --dry-run

# Generate summary for current week
python3 main.py --this-week --dry-run

# Generate summary for a specific week (any date in that Mon-Sun week)
python3 main.py --week 2026-02-16 --dry-run

# Send email instead of saving locally
python3 main.py --last-week
```

## Pipeline Steps

1. **Fetch calendar events** from Google Calendar for the target week
2. **Fetch meeting notes** from a Google Drive folder
3. **Match notes to meetings** using fuzzy title/date matching
4. **Categorize meetings** with Claude (Haiku) into: 1:1, Team Sync, External Meeting, Fundraising, Interview, Project Meeting, All-Hands, Social/Offsite, Other
5. **Summarize meeting notes** with Claude (Haiku)
6. **Group meetings into engagements** by external company domain
7. **Search Gmail** for related email threads per engagement
8. **Load feedback corrections** from Google Sheet + extract learned rules
9. **Summarize engagements** with Claude (Sonnet) — combines meetings + emails + notes
10. **Render HTML email** from Jinja2 template and send via Gmail

## Architecture

```
main.py                          # CLI entry point, orchestrates the pipeline
config.yaml                      # All configuration (credentials, company info, feedback)
prompt_context.md                # Auto-generated learned rules from user feedback
auth/google_auth.py              # OAuth2 flow for Google APIs
services/
  calendar_service.py            # Fetches events for a date range
  drive_service.py               # Reads meeting notes from Drive folder
  gmail_service.py               # Sends HTML email via Gmail API
  email_service.py               # Searches Gmail for engagement context
  claude_service.py              # Categorization, summarization, rule extraction
  feedback_service.py            # Google Sheet corrections + learned rules
models/types.py                  # Dataclasses: Meeting, MeetingNote, EngagementSummary
matching/note_matcher.py         # Fuzzy matching of Drive notes to calendar events
templates/summary_email.html     # Jinja2 HTML email template
```

## Model Usage

- **Sonnet** (`claude.model`): Engagement summaries, rule extraction — quality-sensitive, user-facing
- **Haiku** (`claude.fast_model`): Categorization, note summaries — high volume, structured output

## Feedback Loop

Users can click "Flag issue" links in the email to submit corrections via a Google Form. On the next run:
1. Corrections are read from the linked Google Sheet
2. Specific corrections are matched to their engagement and injected into the summarization prompt
3. General rules are extracted from corrections and saved to `prompt_context.md`
4. All learned rules are injected into every future summarization prompt

## Setup

1. Copy `config.example.yaml` to `config.yaml` and fill in your values
2. Copy `.env.example` to `.env` and add your Anthropic API key
3. Optionally copy `prompt_context.example.md` to `prompt_context.md` for pre-built rules
4. Place your Google OAuth `credentials.json` in the project root
5. Install dependencies: `python3 -m venv venv && source venv/bin/activate && pip install -r requirements.txt`

## Requirements

- Google Cloud project with Calendar, Drive, Gmail, Sheets APIs enabled
- OAuth2 credentials (`credentials.json`) from Google Cloud Console
- `ANTHROPIC_API_KEY` environment variable
- Python 3 with venv

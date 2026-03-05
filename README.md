# Meeting Summary Agent

A CLI tool that generates a weekly meeting summary email by pulling data from Google Calendar, Drive, and Gmail, then using Claude to categorize, summarize, and present everything in a formatted HTML email.

## Features

- **Calendar integration** — fetches all meetings for a given week from Google Calendar
- **Meeting notes** — reads notes from a Google Drive folder and fuzzy-matches them to calendar events
- **AI categorization** — automatically categorizes meetings (1:1, Team Sync, External, Fundraising, Interview, etc.)
- **AI summaries** — generates concise engagement summaries combining meetings, notes, and related emails
- **Email context** — searches Gmail for related email threads per engagement
- **Feedback loop** — users can flag issues in the email; corrections are learned and applied to future runs
- **HTML email** — renders a polished summary email and sends it via Gmail

## Prerequisites

- **Python 3.10+**
- **Google Cloud project** with the following APIs enabled:
  - Google Calendar API
  - Google Drive API
  - Gmail API
  - Google Sheets API (optional, for feedback loop)
- **Anthropic API key** — get one at [console.anthropic.com](https://console.anthropic.com)

## Google Cloud Setup

1. Go to the [Google Cloud Console](https://console.cloud.google.com)
2. Create a new project (or select an existing one)
3. Enable the required APIs:
   - Navigate to **APIs & Services > Library**
   - Search for and enable: **Google Calendar API**, **Google Drive API**, **Gmail API**, **Google Sheets API**
4. Create OAuth 2.0 credentials:
   - Go to **APIs & Services > Credentials**
   - Click **Create Credentials > OAuth client ID**
   - Select **Desktop app** as the application type
   - Download the credentials JSON file
5. Save the downloaded file as `credentials.json` in the project root

## Installation

```bash
git clone https://github.com/YOUR_USERNAME/meeting-summary-agent.git
cd meeting-summary-agent

python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

## Configuration

1. **Copy example files:**
   ```bash
   cp config.example.yaml config.yaml
   cp .env.example .env
   cp prompt_context.example.md prompt_context.md  # optional
   ```

2. **Edit `.env`** — add your Anthropic API key:
   ```
   ANTHROPIC_API_KEY=sk-ant-...
   ```

3. **Edit `config.yaml`** — fill in your details:
   - `user.name` — your full name (used for note matching)
   - `user.email_pattern` — the local part of your email (before @), used to filter out your own calendar entries
   - `user.company_name` — your company name (summaries won't describe what it does)
   - `user.company_domains` — your company's email domains
   - `drive.folder_id` — Google Drive folder ID containing meeting notes (optional)

4. **Place `credentials.json`** in the project root (from Google Cloud Console)

5. **First run** — the tool will open a browser window for Google OAuth. After authorizing, a `token.json` file is saved for future runs.

## Usage

```bash
# Activate the virtual environment
source venv/bin/activate

# Generate summary for last week (saves HTML file locally)
python3 main.py --last-week --dry-run

# Generate summary for current week
python3 main.py --this-week --dry-run

# Generate summary for a specific week (any date in that Mon-Sun week)
python3 main.py --week 2026-02-16 --dry-run

# Send the email instead of saving locally
python3 main.py --last-week
```

### Options

| Flag | Description |
|------|-------------|
| `--last-week` | Generate summary for the previous week |
| `--this-week` | Generate summary for the current week |
| `--week YYYY-MM-DD` | Generate summary for the week containing this date |
| `--dry-run` | Save HTML locally instead of sending email |
| `--config PATH` | Path to config file (default: `config.yaml`) |

## How It Works

The tool runs a 10-step pipeline:

1. **Fetch calendar events** from Google Calendar for the target week
2. **Fetch meeting notes** from a Google Drive folder
3. **Match notes to meetings** using fuzzy title/date matching
4. **Categorize meetings** with Claude (Haiku) into predefined categories
5. **Summarize meeting notes** with Claude (Haiku)
6. **Group meetings into engagements** by external company domain
7. **Search Gmail** for related email threads per engagement
8. **Load feedback corrections** from Google Sheet + extract learned rules
9. **Summarize engagements** with Claude (Sonnet) — combines meetings + emails + notes
10. **Render HTML email** from Jinja2 template and send via Gmail

### Meeting Categories

| Category | Description |
|----------|-------------|
| 1:1 | Regular check-ins with one other person |
| Team Sync | Standups, sprint reviews, retros, team meetings |
| External Meeting | Meetings with people from other companies |
| Fundraising | VC meetings, investor calls, pitch practice |
| Interview | Candidate interviews, hiring meetings |
| Project Meeting | Meetings focused on specific projects |
| All-Hands | Company-wide or department-wide meetings |
| Social/Offsite | Social events, team outings, offsites |
| Other | Anything that doesn't fit above |

### Feedback Loop

The generated email includes "Flag issue" links next to each engagement summary. Clicking opens a pre-filled Google Form where you can submit corrections. On the next run:

1. Corrections are read from the linked Google Sheet
2. Specific corrections are matched to their engagement and injected into the summarization prompt
3. General rules are extracted from corrections and saved to `prompt_context.md`
4. All learned rules are applied to every future summarization prompt

To set up the feedback loop:
1. Create a Google Form with fields for month, section name, and correction text
2. Link the form to a Google Sheet
3. Set `feedback.enabled: true` in `config.yaml`
4. Add the form URL template and sheet ID to `config.yaml`

## Project Structure

```
main.py                          # CLI entry point, orchestrates the pipeline
config.example.yaml              # Example configuration (copy to config.yaml)
.env.example                     # Example environment variables
prompt_context.example.md        # Example learned rules
requirements.txt                 # Python dependencies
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

## License

MIT

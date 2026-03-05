#!/usr/bin/env python3
"""Weekly Meeting Summary Agent - generates and emails a meeting summary."""

import argparse
import os
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

import anthropic
import yaml
from dotenv import load_dotenv
from jinja2 import Environment, FileSystemLoader

from auth.google_auth import get_credentials, build_service
from services.calendar_service import fetch_events
from services.drive_service import fetch_notes_from_folder
from services.gmail_service import get_user_email, send_summary_email
from services.claude_service import (
    categorize_meetings,
    summarize_notes,
    group_into_engagements,
    summarize_engagements,
    extract_rules_from_corrections,
    init_company_context,
)
from services.email_service import search_engagement_emails, init_email_company_domains
from services.feedback_service import fetch_corrections, build_feedback_url, load_prompt_context, save_new_rules
from matching.note_matcher import match_notes_to_meetings, init_self_name

CATEGORY_COLORS = {
    "1:1": "#4285f4",
    "Team Sync": "#0f9d58",
    "External Meeting": "#f4b400",
    "Fundraising": "#e91e63",
    "Interview": "#db4437",
    "Project Meeting": "#ab47bc",
    "All-Hands": "#00acc1",
    "Social/Offsite": "#ff7043",
    "Other": "#757575",
}


def load_config(config_path: str) -> dict:
    with open(config_path) as f:
        return yaml.safe_load(f)


def get_week_bounds(ref_date: date) -> tuple[date, date]:
    """Get Monday-Sunday bounds for the week containing ref_date."""
    monday = ref_date - timedelta(days=ref_date.weekday())
    sunday = monday + timedelta(days=6)
    return monday, sunday


def format_week_label(start: date, end: date) -> str:
    """Format a human-readable week label like 'Week of Feb 16-22, 2026'."""
    if start.month == end.month:
        return f"Week of {start.strftime('%b')} {start.day}-{end.day}, {start.year}"
    return f"Week of {start.strftime('%b')} {start.day} - {end.strftime('%b')} {end.day}, {end.year}"


def compute_stats(meetings: list) -> dict:
    """Compute overview statistics."""
    if not meetings:
        return {
            "busiest_day": "N/A",
            "unique_attendees": 0,
        }

    day_counts = Counter()
    all_attendees = set()

    for m in meetings:
        day_str = m.start.strftime("%A, %b %d")
        day_counts[day_str] += 1

        for a in m.attendees:
            all_attendees.add(a.get("email", "").lower())

    busiest_day = day_counts.most_common(1)[0][0]

    return {
        "busiest_day": busiest_day,
        "unique_attendees": len(all_attendees),
    }


def render_email(
    meetings: list,
    engagement_summaries: list,
    stats: dict,
    period_label: str,
) -> str:
    """Render the HTML email from the Jinja2 template."""
    template_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")
    env = Environment(loader=FileSystemLoader(template_dir))
    template = env.get_template("summary_email.html")

    # Group engagement summaries by category
    categories = defaultdict(list)
    for es in engagement_summaries:
        categories[es.category].append(es)

    # Sort categories by total meeting count (descending)
    sorted_categories = dict(
        sorted(
            categories.items(),
            key=lambda x: sum(len(e.meetings) for e in x[1]),
            reverse=True,
        )
    )

    return template.render(
        period_label=period_label,
        total_meetings=len(meetings),
        unique_attendees=stats["unique_attendees"],
        busiest_day=stats["busiest_day"],
        categories=sorted_categories,
        category_colors=CATEGORY_COLORS,
        generation_date=datetime.now().strftime("%B %d, %Y at %I:%M %p"),
    )


def main():
    parser = argparse.ArgumentParser(description="Weekly Meeting Summary Agent")
    week_group = parser.add_mutually_exclusive_group(required=True)
    week_group.add_argument(
        "--week", type=str,
        help="Any date in the target week (YYYY-MM-DD)",
    )
    week_group.add_argument(
        "--this-week", action="store_true",
        help="Generate summary for the current week",
    )
    week_group.add_argument(
        "--last-week", action="store_true",
        help="Generate summary for the previous week",
    )
    parser.add_argument(
        "--config", type=str, default="config.yaml",
        help="Path to config file",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Generate HTML file instead of sending email",
    )
    args = parser.parse_args()

    load_dotenv()

    # Determine target week
    today = date.today()
    if args.this_week:
        ref_date = today
    elif args.last_week:
        ref_date = today - timedelta(weeks=1)
    else:
        try:
            ref_date = date.fromisoformat(args.week)
        except ValueError:
            print("Error: --week must be in YYYY-MM-DD format (e.g., 2026-02-16)")
            sys.exit(1)

    week_start, week_end = get_week_bounds(ref_date)
    week_label = format_week_label(week_start, week_end)
    iso_week = f"{week_start.isocalendar()[0]}-W{week_start.isocalendar()[1]:02d}"

    # Load config
    config = load_config(args.config)
    claude_model = config.get("claude", {}).get("model", "claude-sonnet-4-5-20250929")
    claude_fast_model = config.get("claude", {}).get("fast_model", claude_model)

    # Initialize user/company context from config
    user_config = config.get("user", {})
    self_pattern = user_config.get("email_pattern", "")
    user_name = user_config.get("name", "")
    company_name = user_config.get("company_name", "")
    company_domains = user_config.get("company_domains", [])
    if company_name and company_domains:
        init_company_context(company_name, company_domains)
        init_email_company_domains(company_domains)
    if user_name:
        init_self_name(user_name)

    # Authenticate with Google
    print("Authenticating with Google...")
    creds = get_credentials(config)
    cal_service = build_service(creds, "calendar", "v3")
    drive_service = build_service(creds, "drive", "v3")
    gmail_service = build_service(creds, "gmail", "v1")

    # Initialize Anthropic client
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        print("Error: ANTHROPIC_API_KEY environment variable is not set.")
        sys.exit(1)
    claude_client = anthropic.Anthropic(api_key=api_key)

    # Step 1: Fetch calendar events
    print(f"Fetching calendar events for {week_label}...")
    meetings = fetch_events(cal_service, week_start, week_end, self_pattern=self_pattern)
    print(f"  Found {len(meetings)} meetings.")

    if not meetings:
        print("No meetings found for this week. Exiting.")
        sys.exit(0)

    # Step 2: Fetch notes from Drive
    folder_id = config.get("drive", {}).get("folder_id", "")
    notes = []
    if folder_id and folder_id != "YOUR_FOLDER_ID_HERE":
        print("Fetching meeting notes from Google Drive...")
        notes = fetch_notes_from_folder(drive_service, folder_id)
        print(f"  Found {len(notes)} notes.")
    else:
        print("Skipping Drive notes (no folder_id configured).")

    # Step 3: Match notes to meetings
    if notes:
        print("Matching notes to calendar events...")
        meetings = match_notes_to_meetings(meetings, notes, debug=True)
        matched = sum(1 for m in meetings if m.matched_note)
        print(f"  Matched {matched} notes to meetings.")

    # Step 4: Categorize meetings
    print("Categorizing meetings with Claude...")
    meetings = categorize_meetings(claude_client, meetings, claude_fast_model)

    # Step 5: Summarize meeting notes
    matched_notes = [m.matched_note for m in meetings if m.matched_note]
    if matched_notes:
        print("Summarizing meeting notes with Claude...")
        matched_notes = summarize_notes(claude_client, matched_notes, claude_fast_model)

    # Step 6: Group meetings into engagements
    print("Grouping meetings into engagements...")
    engagements = group_into_engagements(meetings)
    print(f"  Found {len(engagements)} engagements.")

    # Step 7: Search emails for engagement context
    print("Searching emails for engagement context...")
    email_context = search_engagement_emails(gmail_service, engagements, week_start, week_end)
    print(f"  Found email context for {len(email_context)} engagements.")

    # Step 8: Build note summaries lookup
    note_summaries = {}
    for m in meetings:
        if m.matched_note and m.matched_note.summary:
            note_summaries[m.event_id] = m.matched_note.summary

    # Step 9: Load past feedback and learned rules
    feedback_config = config.get("feedback", {})
    corrections = []
    prompt_context, existing_rules = load_prompt_context()

    if feedback_config.get("enabled") and feedback_config.get("sheet_id"):
        print("Loading past feedback corrections...")
        sheets_service = build_service(creds, "sheets", "v4")
        corrections = fetch_corrections(sheets_service, feedback_config["sheet_id"])
        print(f"  Found {len(corrections)} corrections.")

        # Extract general rules from new corrections
        if corrections:
            print("Extracting general rules from feedback...")
            new_rules = extract_rules_from_corrections(
                claude_client, corrections, existing_rules, claude_model
            )
            if new_rules:
                save_new_rules(new_rules)
                existing_rules.extend(new_rules)
                # Reload the full context
                prompt_context, _ = load_prompt_context()

    if existing_rules:
        print(f"  Applying {len(existing_rules)} learned rules to summaries.")

    # Step 10: Summarize engagements (meetings + emails + notes combined)
    print("Summarizing engagements with Claude...")
    engagement_summaries = summarize_engagements(
        claude_client, engagements, email_context, note_summaries, claude_model,
        corrections=corrections,
        learned_rules=existing_rules,
    )
    print(f"  Generated {len(engagement_summaries)} engagement summaries.")

    # Add feedback URLs to engagement summaries
    form_url_template = feedback_config.get("form_url", "")
    if form_url_template:
        for es in engagement_summaries:
            es.feedback_url = build_feedback_url(form_url_template, week_label, es.entity_name, es.summary or "")

    # Step 11: Compute stats and render email
    stats = compute_stats(meetings)
    print("Rendering email...")
    html = render_email(meetings, engagement_summaries, stats, week_label)

    # Step 12: Send or save
    subject_template = config.get("email", {}).get(
        "subject_template", "Your Meeting Summary for {week_label}"
    )
    subject = subject_template.format(week_label=week_label)

    if args.dry_run:
        output_path = f"summary_{iso_week}.html"
        with open(output_path, "w") as f:
            f.write(html)
        print(f"Dry run: HTML saved to {output_path}")
    else:
        user_email = get_user_email(gmail_service)
        print(f"Sending email to {user_email}...")
        result = send_summary_email(gmail_service, user_email, subject, html)
        print(f"Email sent! Message ID: {result.get('id')}")

    print("Done!")


if __name__ == "__main__":
    main()

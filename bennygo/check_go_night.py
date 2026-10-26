"""
Looks for upcoming "GO night" events in the Heidelberger Spieletreff Meetup group
and emails the registration link for each one it hasn't mentioned before.

Runs every day on GitHub (see .github/workflows/bennygo.yml).
To test it with a saved calendar, without sending mail:  python check_go_night.py calendar.ics --dry-run

Needs these environment variables to send mail (set them as repository secrets):
  SMTP_USER      the Gmail address to send from
  SMTP_PASSWORD  a Gmail app password (https://myaccount.google.com/apppasswords)
  MAIL_TO        where to send the notification
"""

import json
import os
import re
import smtplib
import sys
import urllib.request
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo

FEED_URL = "https://www.meetup.com/heidelberger-spieletreff/events/ical/"
TITLE = re.compile(r"go[\s-]*night", re.IGNORECASE)
SEEN_FILE = Path(__file__).resolve().parent / "seen.json"
TIMEZONE = ZoneInfo("Europe/Berlin")


def load_calendar(source):
    if source:
        return Path(source).read_text(encoding="utf-8")
    request = urllib.request.Request(FEED_URL, headers={"User-Agent": "Mozilla/5.0 (personal script)"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8")


def parse_events(calendar):
    """Returns one dict per event, e.g. {"SUMMARY": "...", "DTSTART": "20261110T183000", "URL": "..."}"""
    if "BEGIN:VCALENDAR" not in calendar:
        raise ValueError("This doesn't look like a calendar - did Meetup change the feed?")
    # Long lines are wrapped: a line starting with a space continues the previous one
    calendar = re.sub(r"\r?\n[ \t]", "", calendar)
    events = []
    for block in re.findall(r"BEGIN:VEVENT\r?\n(.*?)END:VEVENT", calendar, re.DOTALL):
        fields = {}
        for line in block.splitlines():
            key, _, value = line.partition(":")
            fields[key.split(";")[0]] = value.replace("\\,", ",").replace("\\;", ";")
        events.append(fields)
    return events


def starts_at(event):
    return datetime.strptime(event["DTSTART"][:15], "%Y%m%dT%H%M%S").replace(tzinfo=TIMEZONE)


def send_mail(events):
    message = EmailMessage()
    message["Subject"] = "BennyGo: new GO night - " + ", ".join(e["SUMMARY"] for e in events)
    message["From"] = os.environ["SMTP_USER"]
    message["To"] = os.environ["MAIL_TO"]
    message.set_content("\n\n".join(
        f"{e['SUMMARY']}\n{starts_at(e):%A, %d %B %Y, %H:%M}\nRegister: {e['URL']}" for e in events
    ))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as server:
        server.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        server.send_message(message)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry_run = "--dry-run" in sys.argv
    seen = set(json.loads(SEEN_FILE.read_text())) if SEEN_FILE.exists() else set()
    now = datetime.now(TIMEZONE)

    new = []
    for event in parse_events(load_calendar(args[0] if args else None)):
        if not TITLE.search(event.get("SUMMARY", "")) or event.get("STATUS") == "CANCELLED":
            continue
        if starts_at(event) < now or event["UID"] in seen:
            continue
        new.append(event)

    if not new:
        print("Nothing new")
        return
    for event in new:
        print(f"New: {event['SUMMARY']} ({starts_at(event):%Y-%m-%d}) {event['URL']}")
    if dry_run:
        return
    send_mail(new)
    seen.update(e["UID"] for e in new)
    SEEN_FILE.write_text(json.dumps(sorted(seen), indent=2) + "\n")


if __name__ == "__main__":
    main()

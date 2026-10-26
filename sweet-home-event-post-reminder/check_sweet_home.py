"""
Checks whether an upcoming "Sweet Home" event is posted in the
Heidelberg Events Meetup calendar.

If there is none, it looks up the last Sweet Home event on Meetup's
past events page (to copy it), and exits with code 3, so the workflow
sends a reminder (see .github/workflows/sweet-home-event-post-reminder.yml).

To test it with saved files:  python check_sweet_home.py [calendar.ics] [past-events.html]
"""

import json
import os
import re
import sys
import urllib.request
from datetime import date
from pathlib import Path

TITLE = re.compile(r"sweet\s*home", re.IGNORECASE)
FEED_URL = "https://www.meetup.com/heidelberg-events/events/ical/"
PAST_URL = "https://www.meetup.com/heidelberg-events/events/?type=past"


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


def date_and_time(stamp):
    """ "20261110T183000" -> ("2026-11-10", "18:30") """
    return f"{stamp[0:4]}-{stamp[4:6]}-{stamp[6:8]}", f"{stamp[9:11]}:{stamp[11:13]}"


def last_event(source):
    """Link of the most recent past Sweet Home event, or the past events page if it can't be found."""
    try:
        if source:
            page = Path(source).read_text(encoding="utf-8")
        else:
            request = urllib.request.Request(PAST_URL, headers={"User-Agent": "Mozilla/5.0 (personal script)"})
            with urllib.request.urlopen(request, timeout=30) as response:
                page = response.read().decode("utf-8")
        # The page carries its events as JSON in a <script id="__NEXT_DATA__"> tag
        data = json.loads(re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.DOTALL).group(1))
        events = [
            value for key, value in data["props"]["pageProps"]["__APOLLO_STATE__"].items()
            if key.startswith("Event:") and TITLE.search(value.get("title", "")) and value.get("eventUrl")
        ]
        return max(events, key=lambda event: event["dateTime"])["eventUrl"]
    except Exception as error:  # Meetup changed the page: still send the reminder
        print(f"Couldn't find the last Sweet Home event ({error!r})")
        return PAST_URL


def main():
    calendar_file = sys.argv[1] if len(sys.argv) > 1 else None
    past_file = sys.argv[2] if len(sys.argv) > 2 else None
    today = date.today().isoformat()
    upcoming = sorted(
        date_and_time(event["DTSTART"])[0]
        for event in parse_events(load_calendar(calendar_file))
        if TITLE.search(event.get("SUMMARY", ""))
        and event.get("STATUS") != "CANCELLED"
        and date_and_time(event["DTSTART"])[0] >= today
    )
    if upcoming:
        print(f"Next Sweet Home event: {upcoming[0]}")
        return 0

    print("No upcoming Sweet Home event on Meetup")
    link = last_event(past_file)
    print(f"Last Sweet Home event: {link}")
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write(f"last_event={link}\n")
    return 3


if __name__ == "__main__":
    sys.exit(main())

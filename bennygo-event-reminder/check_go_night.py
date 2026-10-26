"""
Looks for upcoming "GO night" events in the Heidelberger Spieletreff Meetup group
and emails the registration link for each one it hasn't mentioned before,
together with what is different from the previous GO night.

It also emails again when an event it already mailed changes (date, time,
title, description...), is cancelled, or disappears from the group.
Everything it knows is kept in seen.json next to this script.

Runs every day on GitHub (see .github/workflows/bennygo-event-reminder.yml).
To test it with a saved calendar, without sending or saving anything:  python check_go_night.py calendar.ics --dry-run

Needs these environment variables to send mail (set them as repository secrets):
  SMTP_USER      the Gmail address to send from
  SMTP_PASSWORD  a Gmail app password (https://myaccount.google.com/apppasswords)
  MAIL_TO        where to send the notification
"""

import difflib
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


FIELDS = ("SUMMARY", "DTSTART", "DTEND", "DESCRIPTION", "STATUS")


def snapshot(event):
    """What we remember about an event, to spot changes later."""
    return {"state": "cancelled" if event.get("STATUS") == "CANCELLED" else "active",
            "url": event["URL"], **{field: event.get(field, "") for field in FIELDS}}


def nice(stamp):
    return datetime.strptime(stamp[:15], "%Y%m%dT%H%M%S").strftime("%A, %d %B %Y, %H:%M")


def facts(saved, with_date):
    """Readable values to compare. Without the date, only weekday and times (for comparing two different evenings)."""
    start = datetime.strptime(saved["DTSTART"][:15], "%Y%m%dT%H%M%S")
    end = saved["DTEND"][9:11] + ":" + saved["DTEND"][11:13] if saved["DTEND"] else "?"
    result = {"Title": saved["SUMMARY"],
              "Weekday": start.strftime("%A"),
              "Time": f"{start:%H:%M}-{end}"}
    if with_date:
        result = {"Date": start.strftime("%d %B %Y"), **result}
        result["Status"] = saved["state"]
    return result


def differences(old, new, with_date):
    """Lines describing what is different between two saved events."""
    lines = []
    old_facts, new_facts = facts(old, with_date), facts(new, with_date)
    for name in new_facts:
        if old_facts[name] != new_facts[name]:
            lines.append(f"- {name}: {old_facts[name]} -> {new_facts[name]}")
    if old["DESCRIPTION"] != new["DESCRIPTION"]:
        lines.append("- Description changed:")
        before = old["DESCRIPTION"].replace("\\n", "\n").splitlines()
        after = new["DESCRIPTION"].replace("\\n", "\n").splitlines()
        shown = [l for l in difflib.unified_diff(before, after, lineterm="", n=0) if l[:1] in "+-" and l[:3] not in ("+++", "---")]
        lines += ["    " + l[:150] for l in shown[:12]]
        if len(shown) > 12:
            lines.append(f"    ... and {len(shown) - 12} more lines")
    return lines


def previous_event(seen, uid, saved):
    """The most recent remembered GO night that took place before this one."""
    earlier = [s for u, s in seen.items() if u != uid and s["DTSTART"] < saved["DTSTART"]]
    return max(earlier, key=lambda s: s["DTSTART"], default=None)


def describe_new(seen, uid, saved):
    text = f"NEW: {saved['SUMMARY']}\n{nice(saved['DTSTART'])}\nRegister: {saved['url']}\n"
    before = previous_event(seen, uid, saved)
    if before is None:
        return text + "\n(No earlier GO night on record to compare with.)"
    changes = differences(before, saved, with_date=False)
    heading = f"Compared with the previous GO night ({nice(before['DTSTART'])[:-7]}):"
    return text + "\n" + heading + "\n" + ("\n".join(changes) if changes else "- nothing different")


def describe_change(old, saved):
    kind = {"cancelled": "CANCELLED", "removed": "REMOVED"}.get(saved["state"], "UPDATED")
    text = f"{kind}: {saved['SUMMARY']}\n{nice(saved['DTSTART'])}\n{saved['url']}\n"
    if saved["state"] == "removed":
        return text + "\nThis event is no longer listed in the group."
    return text + "\nWhat changed:\n" + "\n".join(differences(old, saved, with_date=True))


def send_mail(subject, body):
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = os.environ["SMTP_USER"]
    message["To"] = os.environ["MAIL_TO"]
    message.set_content(body)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as server:
        server.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        server.send_message(message)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry_run = "--dry-run" in sys.argv
    seen = json.loads(SEEN_FILE.read_text()) if SEEN_FILE.exists() else {}
    now = datetime.now(TIMEZONE)
    now_stamp = now.strftime("%Y%m%dT%H%M%S")

    events = parse_events(load_calendar(args[0] if args else None))
    listed = {event["UID"] for event in events}
    updated = dict(seen)
    parts, subjects = [], []

    for event in events:
        if not TITLE.search(event.get("SUMMARY", "")) or event["DTSTART"][-15:] < now_stamp:
            continue
        uid, saved = event["UID"], snapshot(event)
        if uid not in seen:
            if saved["state"] == "cancelled":
                continue  # never mailed, no point in telling about it now
            parts.append(describe_new(seen, uid, saved))
            subjects.append("new GO night")
        elif {k: seen[uid].get(k) for k in saved} != saved:
            parts.append(describe_change(seen[uid], saved))
            subjects.append("GO night " + ("cancelled" if saved["state"] == "cancelled" else "updated"))
        else:
            continue
        updated[uid] = saved

    # Mailed events that vanished from the feed before they took place
    for uid, saved in seen.items():
        if uid not in listed and saved["state"] == "active" and saved["DTSTART"][-15:] >= now_stamp:
            saved = {**saved, "state": "removed"}
            parts.append(describe_change(seen[uid], saved))
            subjects.append("GO night removed")
            updated[uid] = saved

    if not parts:
        print("Nothing new")
        return
    subject = "BennyGo event reminder: " + " / ".join(dict.fromkeys(subjects))
    body = "\n\n----\n\n".join(parts)
    print(subject + "\n\n" + body)
    if dry_run:
        return
    send_mail(subject, body)
    SEEN_FILE.write_text(json.dumps(updated, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()

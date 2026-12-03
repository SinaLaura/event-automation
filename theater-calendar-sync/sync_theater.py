"""
Keeps the Theater Heidelberg programme "for an international audience", and its concerts, in sync with a
Google calendar.

Once a week (see .github/workflows/theater-calendar-sync.yml) it reads two filtered calendar pages of
https://www.theaterheidelberg.de: "For an international audience" and "Concerts". Concerts are rarely labelled
for an international audience, but most need no language, so they are read from their own filter.
It groups the performances by production and makes sure each production has ONE calendar entry:

  - the entry sits on the first date of the production
  - its description has the play's description, the "Info" box of the production page (language, duration,
    age recommendation ...), all further dates and the link to the production page
  - a production that is not in the calendar yet is added
  - a production that is already in the calendar is updated when dates are added, moved or cancelled

Left out: events for children, families or young people (labelled "For children and families", recommended for
under 14-year-olds, or "for young people" / "Family Concert" in the title or subtitle)
and events shorter than 45 minutes.

New entries are only made once their first date is at most 2 months ahead, so a new season arrives a few
entries per week instead of all at once (and the guests get a few invitations per week). Entries that exist
are kept up to date however far ahead they are.

It never deletes anything. If you delete an entry yourself, it is not added again.
If you move an entry to a later performance yourself, the performances you passed over are remembered as
skipped: the entry stays on your date, and only moves again to a performance added later that comes earlier.
Entries made by the earlier import (theater-heidelberg.ics) are recognised by the production link in
their description and taken over; on that first take-over only the title and description are changed.

Everything is read from the English version of the website, so titles and descriptions are in English.

What it remembers is kept in state.json next to this script.

New entries invite the guests in the INVITE_EMAILS secret (the invitation mail is sent when the entry is created).
Entries that already exist keep their guests: nobody is added to them later.

Needs these environment variables (repository secrets) to write to your Google Calendar as yourself.
Run authorize_google.py once to get them (see README):
  GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REFRESH_TOKEN
  GOOGLE_CALENDAR_ID           the calendar to write to, e.g. your Gmail address
Optional:
  INVITE_EMAILS                guests of new entries, comma separated (kept as a secret so no address is in the code)

Try it without changing anything:  python3 sync_theater.py --dry-run
Offline, with saved pages:         python3 sync_theater.py --dry-run --listing-file listing.html --program-dir pages/
                                   (pages/22223.html is the production page of /en/programm/22223-orlando)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo

BASE_URL = "https://www.theaterheidelberg.de"
LISTING_URL = BASE_URL + "/en/kalender?f[]=24036"  # the site's filter "For an international audience"
CONCERTS_URL = BASE_URL + "/en/kalender?f[]=23845"  # the site's filter "Concerts"
AUDIENCE_LABEL = "for an international audience"
CHILDREN_LABEL = "for children and families"
ADULT_AGE = 14  # an age recommendation below this means the event is made for children or young people
# Title or subtitle says who it is made for ("Concert for Young People 1", "Family Concert 2"). Only "for ..." counts:
# "with the children's and youth choir" names who sings, not who it is for.
YOUNG_AUDIENCE = re.compile(r"\bfor (young people|young audiences?|children|families|kids|tiny ears)\b"
                            r"|\b(family|children's|youth) concerts?\b", re.IGNORECASE)
MIN_MINUTES = 45  # shorter events are left out
MONTHS_AHEAD = 2  # new entries only for productions whose first date is at most this far ahead
STATE_FILE = Path(__file__).resolve().parent / "state.json"
TIMEZONE = ZoneInfo("Europe/Berlin")
TIMEZONE_NAME = "Europe/Berlin"

SUMMARY_SUFFIX = " (Theater Heidelberg)"
DEFAULT_MINUTES = 120  # when neither the listing nor the production page says how long it lasts
REMINDERS = [{"method": "popup", "minutes": 1440}, {"method": "popup", "minutes": 60}]  # silent, no alarms
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]  # not %b: that follows the locale
THEATER_ADDRESS = "Theater Heidelberg, Theaterstraße 4, 69117 Heidelberg"
KNOWN_LOCATIONS = {
    "Zwinger, Bühne 1": "Zwinger, Bühne 1, " + THEATER_ADDRESS,
    "Karlstorbahnhof": "Karlstorbahnhof, Am Karlstor 1, 69117 Heidelberg",
}
CONCERT_HALL = "Konzerthaus Stadthalle Heidelberg"
CONCERT_HALL_ADDRESS = "Neckarstaden 24, 69117 Heidelberg"


# ----------------------------------------------------------------------------------------------
# Reading the website
# ----------------------------------------------------------------------------------------------

VOID_TAGS = {"br", "img", "input", "meta", "link", "hr", "source", "wbr", "col", "area", "base", "embed", "track"}


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


class Node:
    """A tiny HTML tree, just enough to look things up by tag and class."""

    def __init__(self, tag, attrs, parent=None):
        self.tag, self.attrs, self.parent, self.children = tag, dict(attrs), parent, []

    @property
    def classes(self):
        return (self.attrs.get("class") or "").split()

    def walk(self):
        for child in self.children:
            if isinstance(child, Node):
                yield child
                yield from child.walk()

    def find_all(self, tag=None, cls=None):
        return [n for n in self.walk() if (tag is None or n.tag == tag) and (cls is None or cls in n.classes)]

    def find(self, tag=None, cls=None):
        found = self.find_all(tag, cls)
        return found[0] if found else None

    def text(self, skip=None):
        parts = []

        def collect(node):
            for child in node.children:
                if isinstance(child, str):
                    parts.append(child)
                elif child.tag not in ("script", "style") and not (skip and skip(child)):
                    collect(child)

        collect(self)
        return clean(" ".join(parts))


class TreeBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("root", {})
        self.current = self.root

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs, self.current)
        self.current.children.append(node)
        if tag not in VOID_TAGS:
            self.current = node

    def handle_startendtag(self, tag, attrs):
        self.current.children.append(Node(tag, attrs, self.current))

    def handle_endtag(self, tag):
        node = self.current
        while node is not None and node.tag != tag:
            node = node.parent
        if node is not None and node.parent is not None:
            self.current = node.parent

    def handle_data(self, data):
        self.current.children.append(data)


def parse_html(html_text: str) -> Node:
    builder = TreeBuilder()
    builder.feed(html_text)
    builder.close()
    return builder.root


@dataclass
class Item:
    """One performance as listed on the calendar page."""
    day: date
    start: time
    end: time | None
    stage: str
    title: str
    href: str
    subtitle: str
    genre: str
    labels: list[str]  # e.g. "For an international audience", "For children and families"
    festival: str
    info: str
    remark: str  # about tickets, e.g. "Ticket sales start later"
    ticket_url: str
    premiere: bool
    cancelled: bool
    international: bool

    @property
    def concert(self) -> bool:
        return self.genre.lower().startswith("concert")

    @property
    def age(self) -> int | None:
        """Age recommendation, from the genre label "Concert (4+)"."""
        found = re.search(r"\((\d+)\+\)", self.genre)
        return int(found.group(1)) if found else None

    @property
    def for_children(self) -> bool:
        return (any(label.lower() == CHILDREN_LABEL for label in self.labels)
                or (self.age is not None and self.age < ADULT_AGE)
                or bool(YOUNG_AUDIENCE.search(self.title.replace("’", "'") + " / " + self.subtitle.replace("’", "'"))))

    @property
    def pid(self) -> str:
        return re.search(r"/programm/(\d+)", self.href).group(1)

    @property
    def key(self) -> str:
        # Same production page can carry a differently named event ("... – Sneak Preview"): own entry
        return f"{self.pid}|{normalize_title(self.title)}"

    @property
    def begins(self) -> datetime:
        return datetime.combine(self.day, self.start)


TIME_RANGE = re.compile(r"(\d{1,2}):(\d{2})(?:\s*[–—-]\s*(\d{1,2}):(\d{2}))?")
CANCELLED = re.compile(r"\bcancell?ed\b|entfällt|abgesagt", re.IGNORECASE)


def normalize_title(title: str) -> str:
    return clean(title.replace("’", "'"))


def ticket_remark(box: Node | None) -> str:
    if box is None:
        return ""
    text = box.text(skip=lambda n: n.tag == "a" and "button--ticket" in n.classes)
    if re.search(r"at a later date|vorverkauf", text, re.IGNORECASE):
        since = re.search(r"on sale from ([\d.]*\d)", text, re.IGNORECASE)
        return "Ticket sales start later" + (f" (from {since.group(1)}.)" if since else "")
    return text


def info_lines(box: Node | None) -> str:
    """The notes under the time. The site nests <p> in <p>, so only the innermost ones are read, each once."""
    if box is None:
        return ""
    lines = []
    for p in box.find_all("p"):
        if not p.find("p") and p.text() and p.text() not in lines:
            lines.append(p.text())
    return " · ".join(lines)


def readable_genre(label: str) -> str:
    return label.capitalize() if label.isupper() else label


def parse_item(node: Node, day: date) -> Item:
    clock = TIME_RANGE.search((node.find(cls="calendar-item__time") or Node("x", {})).text())
    if not clock:
        raise ValueError(f"No time found for a performance on {day}")
    start = time(int(clock.group(1)), int(clock.group(2)))
    end = time(int(clock.group(3)), int(clock.group(4))) if clock.group(3) else None

    title_link = node.find("a", "calendar-item__title")
    title = (title_link.find("span") or title_link).text()
    highlights = [s.text() for s in (node.find(cls="calendar-item__highlightattributes") or Node("x", {})).find_all("span")]
    labels = [n.text() for cls in ("calendar-arrtibute", "calendar-attribute") for n in node.find_all(cls=cls)]
    ticket_link = node.find("a", "button--ticket")
    info_box = node.find(cls="calendar-item__info")

    return Item(
        day=day, start=start, end=end,
        stage=(node.find(cls="calendar-item__stages") or Node("x", {})).text(),
        title=title,
        href=title_link.attrs["href"],
        subtitle=(node.find(cls="calendar-item__subtitle") or Node("x", {})).text(),
        # "Dance (15+)"; concerts without an age recommendation are just "Concert"
        genre=next((readable_genre(h) for h in highlights if re.search(r"\(\d+\+\)", h) or h.lower() == "concert"), ""),
        labels=labels,
        festival=(node.find(cls="calendar-item__festival") or Node("x", {})).text().title(),
        info=info_lines(info_box),
        remark=ticket_remark(node.find(cls="activity-ticket")),
        ticket_url=ticket_link.attrs.get("href", "") if ticket_link else "",
        premiere="calendar-item--premiere" in node.classes or any(h.upper() == "PREMIERE" for h in highlights),
        cancelled="calendar-item--cancelled" in node.classes or bool(CANCELLED.search(node.text())),
        international=any(label.lower() == AUDIENCE_LABEL for label in labels),
    )


def parse_listing(html_text: str) -> list[Item]:
    items = []
    for section in parse_html(html_text).find_all("section", "calendar-section"):
        day = date.fromisoformat(section.attrs["aria-label"])
        items += [parse_item(node, day) for node in section.find_all(cls="calendar-item")]
    return items


@dataclass
class ProgramPage:
    """What the script takes from a production page."""
    paragraphs: list[str]  # the description of the play
    minutes: int | None  # running time, if the page names one
    info: list[str]  # the "Info" box: "in German without surtitles", "Duration: 30 mins.", ...


def info_box(root: Node) -> list[str]:
    """The lines of the "Info" box under the description: free notes first, then "Location: ...", "Duration: ..."."""
    box = root.find(cls="block-productioninfo__item")
    if box is None:
        return []
    lines = []
    for child in box.walk():
        if child.tag == "p" and not child.find("p") and child.text():
            lines.append(child.text())
        elif child.tag == "dt" and child.text():
            value = child.parent.find("dd")
            name = child.text()
            lines.append(f"{name.capitalize() if name.isupper() and value else name}: {value.text()}" if value else name)
    return lines


def parse_program_page(html_text: str) -> ProgramPage:
    """Description, running time and info box of a production page."""
    root = parse_html(html_text)
    block = root.find(cls="block-text")
    paragraphs = [p.text() for p in block.find_all("p") if p.text()] if block else []
    meta = next((m.attrs.get("content", "") for m in root.find_all("meta")
                 if m.attrs.get("property") == "og:description"), "")
    if not paragraphs and meta:  # fallback: the tail of the (shortened) page description
        paragraphs = [clean(meta.split(" // ")[-1])]
    hours = re.search(r"(\d+)\s*(?:hrs?|Std)\.(?:\s*(\d+)\s*(?:mins?|Min)\.)?", meta)
    minutes = re.search(r"(\d+)\s*(?:mins?|Min)\.", meta)
    if hours:
        duration = int(hours.group(1)) * 60 + int(hours.group(2) or 0)
    else:
        duration = int(minutes.group(1)) if minutes else None
    return ProgramPage(paragraphs, duration, info_box(root))


# ----------------------------------------------------------------------------------------------
# Turning performances into calendar entries
# ----------------------------------------------------------------------------------------------

@dataclass
class Production:
    key: str
    pid: str
    title: str
    href: str
    items: list[Item]  # upcoming performances, earliest first

    @property
    def url(self) -> str:
        return BASE_URL + self.href


def wanted(item: Item) -> bool:
    return (item.international or item.concert) and not item.cancelled and not item.for_children


def group_productions(items: list[Item]) -> list[Production]:
    groups: dict[str, list[Item]] = {}
    seen = set()  # a concert for an international audience is on both pages
    for item in items:
        if wanted(item) and (item.key, item.begins) not in seen:
            seen.add((item.key, item.begins))
            groups.setdefault(item.key, []).append(item)
    productions = []
    for key, members in groups.items():
        members.sort(key=lambda i: i.begins)
        productions.append(Production(key, members[0].pid, members[0].title, members[0].href, members))
    return sorted(productions, key=lambda p: p.items[0].begins)


def short_stage(stage: str) -> str:
    return stage.removeprefix("Theater Heidelberg, ")


def location_of(stage: str) -> str:
    if stage in KNOWN_LOCATIONS:
        return KNOWN_LOCATIONS[stage]
    if stage.startswith(CONCERT_HALL):
        return f"{stage}, {CONCERT_HALL_ADDRESS}"
    if stage.startswith("Theater Heidelberg, "):
        return f"{short_stage(stage)}, {THEATER_ADDRESS}"
    return f"{stage}, Heidelberg"


def date_line(item: Item) -> str:
    text = f"{WEEKDAYS[item.day.weekday()]} {item.day.day} {MONTHS[item.day.month - 1]} {item.day.year}, {item.start:%H:%M}"
    if item.end:
        text += f"–{item.end:%H:%M}"
    notes = ["Premiere" if item.premiere else "", item.info, item.remark]
    notes = [n for n in notes if n]
    return text + (" · " + " · ".join(notes) if notes else "")


def build_description(prod: Production, page: ProgramPage | None, anchor: datetime) -> str:
    """Description for the entry that sits at `anchor`: play description, info box, this date, other dates, links."""
    first = prod.items[0]
    # The performance the entry sits on is found by its day, so a time you changed by hand does not matter
    same_day = [i for i in prod.items if i.day == anchor.date()]
    here = min(same_day, key=lambda i: abs(i.begins - anchor), default=None)
    others = [i for i in prod.items if i is not here]

    lines = [first.subtitle] if first.subtitle else []
    lines.append(" · ".join(x for x in (first.genre, *first.labels, short_stage(first.stage), first.festival) if x))
    if page and page.paragraphs:
        lines += ["", "\n\n".join(page.paragraphs)]
    if page and page.info:
        lines += ["", "Info"] + page.info
    if here:
        lines += ["", "This date: " + date_line(here)]
    if others:
        lines += ["", "Other dates:"] + [date_line(i) for i in others]
    lines += ["", "Production page: " + prod.url]
    if here and here.ticket_url:
        lines.append("Tickets for this date: " + here.ticket_url)
    return "\n".join(lines)


def months_later(moment: datetime, months: int) -> datetime:
    """Same day `months` later (the 31st becomes the last day of a shorter month)."""
    month_index = moment.month - 1 + months
    year, month = moment.year + month_index // 12, month_index % 12 + 1
    for day in range(moment.day, 27, -1):
        try:
            return moment.replace(year=year, month=month, day=day)
        except ValueError:
            continue
    return moment.replace(year=year, month=month, day=min(moment.day, 28))


def too_short(prod: Production, minutes: int | None) -> bool:
    """Shorter than MIN_MINUTES, by the listed end time or else the running time on the production page."""
    first = prod.items[0]
    if first.end:
        minutes = (datetime.combine(first.day, first.end) - first.begins).seconds // 60
    return minutes is not None and minutes < MIN_MINUTES


def iso(moment: datetime) -> str:
    return f"{moment:%Y-%m-%dT%H:%M}"


def slot_of(prod: Production, minutes: int | None, item: Item | None = None) -> tuple[datetime, datetime]:
    """Start and end of a performance, the first one unless `item` is given."""
    first = item or prod.items[0]
    start = first.begins
    if first.end:
        end = datetime.combine(first.day, first.end)
        if end <= start:
            end += timedelta(days=1)
    else:
        end = start + timedelta(minutes=minutes or DEFAULT_MINUTES)
    return start, end


def digest(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def local_time(stamp: dict) -> datetime | None:
    """Start or end of a Google event as naive Berlin time (None for all-day entries)."""
    if "dateTime" not in stamp:
        return None
    moment = datetime.fromisoformat(stamp["dateTime"])
    return moment.astimezone(TIMEZONE).replace(tzinfo=None) if moment.tzinfo else moment


def invitees() -> list[dict]:
    """Guests of NEW entries, from the INVITE_EMAILS secret (comma separated)."""
    return [{"email": e.strip()} for e in os.environ.get("INVITE_EMAILS", "").split(",") if e.strip()]


def private_of(event: dict) -> dict:
    return (event.get("extendedProperties") or {}).get("private") or {}


def find_adoptable(prod: Production, events: list[dict], claimed: set[str], prods: list[Production]) -> dict | None:
    """An entry made earlier without this script: its description carries the production link.

    The old entries have German titles ("Hausmarke Tanz", the English page says "In-House Dance"), so the
    title only decides when one production page has several events ("Hausmarke Tanz – Sneak Preview"):
    an equal title wins, otherwise the entry goes to the main event, the one with the shortest title."""
    siblings = [p for p in prods if p.pid == prod.pid]
    main = min(siblings, key=lambda p: len(p.title)) if siblings else prod
    candidates = []
    for event in events:
        if event["id"] in claimed or private_of(event).get("theaterKey") or event.get("status") == "cancelled":
            continue
        linked = re.search(r"/programm/(\d+)", event.get("description") or "")
        if linked and linked.group(1) == prod.pid:
            candidates.append(event)
    titles = {normalize_title(p.title) for p in siblings}
    for event in candidates:
        if normalize_title((event.get("summary") or "").split(SUMMARY_SUFFIX)[0]) == normalize_title(prod.title):
            return event
    if prod is main:
        for event in candidates:
            if normalize_title((event.get("summary") or "").split(SUMMARY_SUFFIX)[0]) not in titles:
                return event
    return None


def reconcile(prods, pages, cal, state, now, log):
    """Compares the website with the calendar and creates / updates entries. `pages` maps pid -> ProgramPage."""
    known = cal.search_events()
    by_id = {e["id"]: e for e in known}
    by_key = {private_of(e)["theaterKey"]: e for e in known if private_of(e).get("theaterKey")}
    claimed: set[str] = set()
    records = state.setdefault("productions", {})

    for prod in prods:
        record = records.get(prod.key, {})
        label = f"{prod.title} ({prod.items[0].day:%d.%m.%Y})"
        if record.get("dismissed"):
            log(f"- skipped, not wanted in the calendar: {label}")
            continue
        page = pages.get(prod.pid)
        minutes = page.minutes if page else None
        if too_short(prod, minutes):
            log(f"- skipped, shorter than {MIN_MINUTES} minutes: {label}")
            continue

        event = None
        if record.get("event_id"):
            event = by_id.get(record["event_id"]) or cal.get_event(record["event_id"])
            if event is None:  # deleted by hand: respect that
                records[prod.key] = {"dismissed": True}
                log(f"- entry was deleted in the calendar, will not be added again: {label}")
                continue
        event = event or by_key.get(prod.key)
        adopted = False
        if event is None:
            event = find_adoptable(prod, known, claimed, prods)
            adopted = event is not None
        if event:
            claimed.add(event["id"])

        start, end = slot_of(prod, minutes)
        slot = f"{start:%Y-%m-%dT%H:%M}/{end:%Y-%m-%dT%H:%M}"

        summary = prod.title + SUMMARY_SUFFIX + (" – Premiere" if prod.items[0].premiere else "")
        if event is None and start > months_later(now, MONTHS_AHEAD):
            log(f"- not yet, more than {MONTHS_AHEAD} months ahead: {label}")
            continue
        if event is None:
            description = build_description(prod, page, start)
            created = cal.insert_event({
                "summary": summary,
                "location": location_of(prod.items[0].stage),
                "description": description,
                "start": {"dateTime": start.isoformat(), "timeZone": TIMEZONE_NAME},
                "end": {"dateTime": end.isoformat(), "timeZone": TIMEZONE_NAME},
                "reminders": {"useDefault": False, "overrides": REMINDERS},
                "extendedProperties": {"private": {"theaterKey": prod.key, "theaterSync": "1"}},
                **({"attendees": guests} if (guests := invitees()) else {}),
            })
            records[prod.key] = {"event_id": created["id"], "slot": slot, "at": slot, "desc_hash": digest(description),
                                 "listed": [iso(i.begins) for i in prod.items]}
            log(f"+ added: {label}, {len(prod.items)} date(s)")
            continue

        patch: dict = {}
        notes: list[str] = []
        calendar_start = local_time(event.get("start", {}))
        calendar_end = local_time(event.get("end", {}))

        # Where the entry should sit: the first listed performance you have not skipped.
        # "slot" in the state is where the entry was last seen in the calendar, "at" the performance it is meant for.
        # If the entry is somewhere else now, you moved it yourself, e.g. from the 1st to the 7th because the 1st does
        # not suit you: the performances you passed over (the 1st) are remembered as skipped. A performance added later
        # (the 6th) was never skipped, so the entry moves there. An entry that already took place is never moved.
        listed_now = [iso(i.begins) for i in prod.items]
        known_before = set(record.get("listed", listed_now))
        skipped = set(record.get("skipped", []))
        placed = record.get("slot", "").split("/")[0]
        moved_by_hand = bool(not adopted and calendar_start and placed and placed != iso(calendar_start))
        at = record.get("at", record.get("slot", slot))
        where = record.get("slot", slot)
        if moved_by_hand:
            where = f"{iso(calendar_start)}/{iso(calendar_end or calendar_start)}"
            if placed[:10] != iso(calendar_start)[:10]:  # another day, not just another time on the same day
                skipped |= {iso(i.begins) for i in prod.items
                            if i.day < calendar_start.date() and iso(i.begins) in known_before}
            chosen = next((i for i in prod.items if i.day == calendar_start.date()), None)
            open_items = [i for i in prod.items if iso(i.begins) not in skipped]
            if chosen or open_items:
                at = "/".join(map(iso, slot_of(prod, minutes, chosen or open_items[0])))
            notes.append(f"you moved it to {calendar_start:%d.%m.%Y %H:%M}" + (f", skipping {len(skipped)} date(s)" if skipped else ""))

        open_items = [i for i in prod.items if iso(i.begins) not in skipped]
        target = open_items[0] if open_items else None
        anchor = calendar_start or start
        if adopted:
            at = where = slot
            if (calendar_start, calendar_end) != (start, end):
                notes.append(f"calendar has {calendar_start:%d.%m.%Y %H:%M}–{calendar_end:%H:%M} but the website says "
                             f"{start:%d.%m.%Y %H:%M}–{end:%H:%M}; left as it is" if calendar_start and calendar_end
                             else "calendar entry is an all-day entry; left as it is")
        elif target and calendar_start and calendar_start > now:
            target_start, target_end = slot_of(prod, minutes, target)
            target_slot = f"{iso(target_start)}/{iso(target_end)}"
            if target_slot != at:
                patch["start"] = {"dateTime": target_start.isoformat(), "timeZone": TIMEZONE_NAME}
                patch["end"] = {"dateTime": target_end.isoformat(), "timeZone": TIMEZONE_NAME}
                anchor = target_start
                at = where = target_slot
                notes.append(f"moved to {target_start:%d.%m.%Y %H:%M}")
        if (not patch.get("start") and calendar_start and calendar_start > now and not adopted
                and not any(i.day == calendar_start.date() for i in prod.items)):
            notes.append(f"the entry is on {calendar_start:%d.%m.%Y}, which is not listed on the website (any more)")

        if page is None:
            notes.append("production page could not be read, description left as it is")
            description = None
        else:
            description = build_description(prod, page, anchor)
            changed_on_site = record.get("desc_hash") != digest(description)
            if description != (event.get("description") or "") and (adopted or changed_on_site):
                patch["description"] = description
                notes.append("description updated")

        if adopted:
            if (event.get("summary") or "") != summary:
                patch["summary"] = summary
                notes.append("title now in English")
            patch["extendedProperties"] = {"private": {"theaterKey": prod.key, "theaterSync": "1"}}
        if patch:
            cal.patch_event(event["id"], patch)
        log(f"{'~' if patch else '='} {'taken over' if adopted else 'checked'}: {label}"
            + (": " + "; ".join(notes) if notes else ""))

        records[prod.key] = {
            "event_id": event["id"],
            "slot": where,
            "at": at,
            "desc_hash": digest(description) if description is not None else record.get("desc_hash", ""),
            "listed": listed_now,
            **({"skipped": sorted(skipped)} if skipped else {}),
        }

    listed = {p.key for p in prods}
    for key, record in records.items():
        if key not in listed and record.get("event_id"):
            log(f"- no longer on the website (or now left out), entry left untouched: {key}")


# ----------------------------------------------------------------------------------------------
# Calendars: Google, or stand-ins for dry runs
# ----------------------------------------------------------------------------------------------

class GoogleCalendar:
    API = "https://www.googleapis.com/calendar/v3"

    def __init__(self, calendar_id: str, client_id: str, client_secret: str, refresh_token: str):
        from google.auth.transport.requests import AuthorizedSession
        from google.oauth2.credentials import Credentials
        credentials = Credentials(
            token=None, refresh_token=refresh_token, client_id=client_id, client_secret=client_secret,
            token_uri="https://oauth2.googleapis.com/token", scopes=["https://www.googleapis.com/auth/calendar"])
        self.session = AuthorizedSession(credentials)
        self.base = f"{self.API}/calendars/{urllib.parse.quote(calendar_id, safe='')}/events"

    def _call(self, method, url, **kwargs):
        response = self.session.request(method, url, timeout=30, **kwargs)
        if method == "GET" and response.status_code in (404, 410):
            return None
        response.raise_for_status()
        return response.json()

    def search_events(self) -> list[dict]:
        now = datetime.now(timezone.utc)
        window = {"timeMin": (now - timedelta(days=450)).strftime("%Y-%m-%dT00:00:00Z"),
                  "timeMax": (now + timedelta(days=900)).strftime("%Y-%m-%dT00:00:00Z"),
                  "maxResults": 250, "showDeleted": "false"}
        found: dict[str, dict] = {}
        for query in ({"q": "theaterheidelberg.de/de/programm"}, {"privateExtendedProperty": "theaterSync=1"}):
            params = {**window, **query}
            while True:
                page = self._call("GET", self.base, params=params)
                for event in page.get("items", []):
                    if event.get("status") != "cancelled":
                        found[event["id"]] = event
                if not page.get("nextPageToken"):
                    break
                params = {**params, "pageToken": page["nextPageToken"]}
        return list(found.values())

    def get_event(self, event_id: str) -> dict | None:
        event = self._call("GET", f"{self.base}/{urllib.parse.quote(event_id, safe='')}")
        return None if event is None or event.get("status") == "cancelled" else event

    def insert_event(self, body: dict) -> dict:
        # sendUpdates=all: the guests get their invitation mail
        return self._call("POST", self.base, json=body, params={"sendUpdates": "all"})

    def patch_event(self, event_id: str, body: dict) -> dict:
        # sendUpdates=none: changed texts or dates update the guests' copy silently, without a mail
        return self._call("PATCH", f"{self.base}/{urllib.parse.quote(event_id, safe='')}", json=body,
                          params={"sendUpdates": "none"})


class EmptyCalendar:
    """Stand-in when there are no credentials (dry run only): pretends the calendar is empty."""

    def search_events(self):
        return []

    def get_event(self, event_id):
        return None


class DryRunCalendar:
    """Reads from the real calendar but only reports what it would write."""

    def __init__(self, inner, log):
        self.inner, self.log, self.count = inner, log, 0

    def search_events(self):
        return self.inner.search_events()

    def get_event(self, event_id):
        return self.inner.get_event(event_id)

    def insert_event(self, body):
        self.count += 1
        guests = len(body.get("attendees", []))  # only the number: the run's log must not show addresses
        self.log(f"  (dry run) would create '{body['summary']}' at {body['start']['dateTime']}"
                 + (f" and invite {guests} guest(s)" if guests else ""))
        return {"id": f"dry-run-{self.count}"}

    def patch_event(self, event_id, body):
        self.log(f"  (dry run) would change {', '.join(body)} of {event_id}")
        return {}


# ----------------------------------------------------------------------------------------------
# Running it
# ----------------------------------------------------------------------------------------------

def fetch(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (personal script)"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8")


def load_state() -> dict:
    return json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else {"productions": {}}


def read_listing(items_html: str, check=lambda item: item.international, label=AUDIENCE_LABEL) -> list[Item]:
    """Performances on a filtered calendar page; `check` must hold for at least one, or the website has changed."""
    items = parse_listing(items_html)
    if not items:
        if "calendar-section" in items_html or "js-filter__item" in items_html:
            return []  # the page works, the season simply has nothing listed right now
        raise RuntimeError("This doesn't look like the theater's calendar page - did the website change?")
    if not any(check(item) for item in items):
        raise RuntimeError(f"{len(items)} performances found, but none labelled "
                           f"'{label}' - did the website change?")
    return items


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--dry-run", action="store_true", help="only report what would change")
    parser.add_argument("--listing-file", help="saved calendar page instead of loading it")
    parser.add_argument("--concerts-file", help="saved concerts calendar page instead of loading it")
    parser.add_argument("--program-dir", help="folder with saved production pages named <id>.html")
    args = parser.parse_args(argv)

    lines: list[str] = []

    def log(message):
        lines.append(message)
        print(message)

    def page_text(path, url):
        return Path(path).read_text(encoding="utf-8") if path else fetch(url)

    items = read_listing(page_text(args.listing_file, LISTING_URL))
    concerts = read_listing(page_text(args.concerts_file, CONCERTS_URL), lambda item: item.concert, "concert")
    prods = group_productions(items + concerts)
    log(f"{len(items)} performances for an international audience and {len(concerts)} concerts on the website, "
        f"{len(prods)} productions without the ones for children")

    pages = {}
    for prod in prods:
        try:
            if args.program_dir:
                page = (Path(args.program_dir) / f"{prod.pid}.html").read_text(encoding="utf-8")
            else:
                page = fetch(prod.url)
            pages[prod.pid] = parse_program_page(page)
        except Exception as error:  # one broken page must not stop the others
            log(f"! could not read the page of {prod.title}: {error!r}")

    names = ("GOOGLE_CALENDAR_ID", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REFRESH_TOKEN")
    secrets = [os.environ.get(name) for name in names]
    if all(secrets):
        calendar = GoogleCalendar(*secrets)
    elif args.dry_run:
        log("(no Google credentials set: pretending the calendar is empty)")
        calendar = EmptyCalendar()
    else:
        raise SystemExit(", ".join(names) + " must all be set")
    if args.dry_run:
        calendar = DryRunCalendar(calendar, log)

    state = load_state()
    reconcile(prods, pages, calendar, state, datetime.now(TIMEZONE).replace(tzinfo=None), log)

    if not args.dry_run:
        STATE_FILE.write_text(json.dumps(state, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            summary.write("### Theater calendar sync\n\n" + "\n".join(f"    {l}" for l in lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

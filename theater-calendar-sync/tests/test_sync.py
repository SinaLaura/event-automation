"""Run with:  python3 -m unittest discover -s theater-calendar-sync/tests"""

import copy
import sys
import unittest
from dataclasses import replace
from datetime import date, datetime, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import sync_theater as sync  # noqa: E402

LISTING = (HERE / "listing_sample.html").read_text(encoding="utf-8")
ORLANDO_PAGE = (HERE / "program_orlando.html").read_text(encoding="utf-8")
NOW = datetime(2026, 12, 3, 12, 0)


class FakeCalendar:
    """A calendar in memory that behaves like the Google one for what the script needs."""

    def __init__(self, events=()):
        self.events = {e["id"]: copy.deepcopy(e) for e in events}
        self.inserted, self.patched, self.counter = [], [], 0

    def search_events(self):
        return [e for e in self.events.values() if e.get("status") != "cancelled"]

    def get_event(self, event_id):
        event = self.events.get(event_id)
        return None if event is None or event.get("status") == "cancelled" else event

    def insert_event(self, body):
        self.counter += 1
        event = {"id": f"new{self.counter}", "status": "confirmed", **copy.deepcopy(body)}
        self.events[event["id"]] = event
        self.inserted.append(event)
        return event

    def patch_event(self, event_id, body):
        self.events[event_id].update(copy.deepcopy(body))
        self.patched.append((event_id, body))
        return self.events[event_id]


def productions(items=None):
    return sync.group_productions(items if items is not None else sync.parse_listing(LISTING))


def pages_for(prods):
    pages = {p.pid: (["Beschreibung von " + p.title + "."], None) for p in prods}
    pages["22223"] = sync.parse_program_page(ORLANDO_PAGE)
    return pages


def run(cal, state=None, prods=None, now=NOW):
    state = state if state is not None else {"productions": {}}
    prods = prods if prods is not None else productions()
    messages = []
    sync.reconcile(prods, pages_for(prods), cal, state, now, messages.append)
    return state, messages


def old_orlando_event():
    """The entry the earlier import made (start moved to 4 Dec, end changed by hand)."""
    return {
        "id": "old-orlando", "status": "confirmed", "summary": "Orlando (Theater Heidelberg)",
        "description": "Orlando – Tim Plegge.\n\nWeitere Termine:\n20.11.2026\n\nhttps://www.theaterheidelberg.de/de/programm/22223-orlando",
        "location": "Marguerre-Saal, Theater Heidelberg, Theaterstraße 4, 69117 Heidelberg",
        "start": {"dateTime": "2026-12-04T19:30:00+01:00", "timeZone": "Europe/Berlin"},
        "end": {"dateTime": "2026-12-04T19:45:00+01:00", "timeZone": "Europe/Berlin"},
    }


class ParsingTest(unittest.TestCase):
    def test_listing(self):
        items = sync.parse_listing(LISTING)
        self.assertEqual(len(items), 10)
        orlando = items[0]
        self.assertEqual((orlando.day, orlando.start, orlando.end), (date(2026, 12, 4), time(19, 30), time(21, 0)))
        self.assertEqual(orlando.stage, "Theater Heidelberg, Marguerre-Saal")
        self.assertEqual(orlando.info, "18:45 Einführung")
        self.assertEqual(orlando.genre, "Tanz (15+)")
        self.assertEqual(orlando.pid, "22223")
        self.assertTrue(orlando.international and not orlando.premiere and not orlando.cancelled)
        self.assertTrue(orlando.ticket_url.endswith("event=15824"))

    def test_special_cases(self):
        by_day = {(i.day, i.title): i for i in sync.parse_listing(LISTING)}
        schubert = by_day[(date(2027, 1, 29), "Herr Schubert … eine Winterreise")]
        self.assertTrue(schubert.premiere)
        self.assertEqual(schubert.genre, "Tanz (12+)")
        sneak = by_day[(date(2027, 2, 4), "Hausmarke Tanz – Sneak Preview")]
        self.assertEqual((sneak.stage, sneak.festival), ("Karlstorbahnhof", "Tanzbiennale Heidelberg"))
        self.assertEqual(by_day[(date(2027, 2, 20), "Hausmarke Tanz")].end, None)
        self.assertEqual(by_day[(date(2027, 5, 30), "Innocence")].remark, "Kartenverkauf startet später")
        self.assertEqual(by_day[(date(2027, 5, 30), "Innocence")].ticket_url, "")
        self.assertIn("Weinprobe", by_day[(date(2027, 4, 18), "The Rake’s Progress")].remark)
        self.assertFalse(by_day[(date(2027, 3, 3), "Nur auf Deutsch")].international)
        self.assertTrue(by_day[(date(2027, 3, 4), "Romeo und Julia")].cancelled)

    def test_program_page(self):
        paragraphs, minutes = sync.parse_program_page(ORLANDO_PAGE)
        self.assertEqual(len(paragraphs), 2)
        self.assertTrue(paragraphs[0].startswith("Inspiriert von Virginia Woolfs"))
        self.assertEqual(minutes, 90)

    def test_grouping_keeps_only_international_and_not_cancelled(self):
        keys = {p.key for p in productions()}
        self.assertEqual(keys, {
            "22223|Orlando", "22253|Herr Schubert … eine Winterreise", "22256|Hausmarke Tanz",
            "22256|Hausmarke Tanz – Sneak Preview", "22287|Babel", "22194|The Rake's Progress", "22184|Innocence"})
        orlando = next(p for p in productions() if p.pid == "22223")
        self.assertEqual([i.day for i in orlando.items], [date(2026, 12, 4), date(2026, 12, 30)])

    def test_page_checks(self):
        with self.assertRaises(RuntimeError):
            sync.read_listing("<html><body>Wartungsarbeiten</body></html>")
        self.assertEqual(sync.read_listing('<div class="filter"><button class="js-filter__item"></button></div>'), [])


class DescriptionTest(unittest.TestCase):
    def setUp(self):
        self.orlando = next(p for p in productions() if p.pid == "22223")
        self.paragraphs, _ = sync.parse_program_page(ORLANDO_PAGE)

    def test_has_play_description_dates_and_links(self):
        text = sync.build_description(self.orlando, self.paragraphs, datetime(2026, 12, 4, 19, 30))
        self.assertIn("Inspiriert von Virginia Woolfs", text)
        self.assertIn("Dieser Termin: Fr 04.12.2026, 19:30–21:00 · 18:45 Einführung", text)
        self.assertIn("Weitere Termine:\nMi 30.12.2026, 19:30–21:00", text)
        self.assertIn("Programm: https://www.theaterheidelberg.de/de/programm/22223-orlando", text)
        self.assertIn("event=15824", text)
        self.assertNotIn("event=15826", text)

    def test_entry_that_already_took_place_lists_all_listed_dates(self):
        text = sync.build_description(self.orlando, self.paragraphs, datetime(2026, 11, 7, 19, 30))
        self.assertNotIn("Dieser Termin", text)
        self.assertIn("Fr 04.12.2026", text)
        self.assertIn("Mi 30.12.2026", text)

    def test_end_time(self):
        innocence = next(p for p in productions() if p.pid == "22184")
        start, end = sync.slot_of(innocence, 165)
        self.assertEqual((end - start).seconds // 60, 165)
        self.assertEqual((sync.slot_of(innocence, None)[1] - start).seconds // 60, sync.DEFAULT_MINUTES)


class ReconcileTest(unittest.TestCase):
    def test_adds_new_productions_with_guest_and_silent_reminders(self):
        cal = FakeCalendar()
        state, _ = run(cal)
        self.assertEqual(len(cal.inserted), 7)
        orlando = next(e for e in cal.inserted if e["summary"].startswith("Orlando"))
        self.assertEqual(orlando["start"]["dateTime"], "2026-12-04T19:30:00")
        self.assertEqual(orlando["end"]["dateTime"], "2026-12-04T21:00:00")
        self.assertEqual([a["email"] for a in orlando["attendees"]], ["friend@example.com"])
        self.assertEqual(orlando["reminders"]["overrides"], sync.REMINDERS)
        self.assertIn("Inspiriert von Virginia Woolfs", orlando["description"])
        schubert = next(e for e in cal.inserted if e["summary"].startswith("Herr Schubert"))
        self.assertTrue(schubert["summary"].endswith("(Theater Heidelberg) – Premiere"))
        self.assertTrue(schubert["location"].startswith("Alter Saal, Theater Heidelberg"))
        sneak = next(e for e in cal.inserted if "Sneak Preview" in e["summary"])
        self.assertIn("Karlstorbahnhof", sneak["location"])
        self.assertEqual(len(state["productions"]), 7)

    def test_second_run_changes_nothing(self):
        cal = FakeCalendar()
        state, _ = run(cal)
        run(cal, state)
        self.assertEqual(len(cal.inserted), 7)
        self.assertEqual(cal.patched, [])

    def test_takes_over_old_entry_but_only_changes_description(self):
        cal = FakeCalendar([old_orlando_event()])
        state, messages = run(cal)
        self.assertEqual(len(cal.inserted), 6)  # Orlando is not added a second time
        event_id, body = cal.patched[0]
        self.assertEqual(event_id, "old-orlando")
        self.assertEqual(set(body), {"description", "extendedProperties"})
        self.assertIn("Inspiriert von Virginia Woolfs", body["description"])
        self.assertTrue(any("left as it is" in m for m in messages))  # 19:45 vs 21:00 is reported, not changed
        self.assertEqual(cal.events["old-orlando"]["end"]["dateTime"], "2026-12-04T19:45:00+01:00")
        self.assertEqual(state["productions"]["22223|Orlando"]["event_id"], "old-orlando")
        self.assertNotIn("attendees", cal.events["old-orlando"])  # nobody is invited to old entries

    def test_new_date_goes_into_the_description(self):
        cal = FakeCalendar()
        state, _ = run(cal)
        items = sync.parse_listing(LISTING)
        orlando = next(i for i in items if i.title == "Orlando")
        items.append(replace(orlando, day=date(2027, 1, 8)))
        run(cal, state, productions(items))
        self.assertEqual(len(cal.patched), 1)
        self.assertIn("Fr 08.01.2027", cal.patched[0][1]["description"])
        self.assertEqual(set(cal.patched[0][1]), {"description"})

    def test_earlier_first_date_moves_the_entry(self):
        cal = FakeCalendar()
        state, _ = run(cal)
        items = sync.parse_listing(LISTING)
        orlando = next(i for i in items if i.title == "Orlando")
        items.append(replace(orlando, day=date(2026, 12, 3)))  # this evening: earlier than the 4th, still ahead of "now"
        run(cal, state, productions(items))
        body = cal.patched[0][1]
        self.assertEqual(body["start"]["dateTime"], "2026-12-03T19:30:00")
        self.assertIn("Dieser Termin: Do 03.12.2026", body["description"])
        self.assertIn("Fr 04.12.2026", body["description"])

    def test_cancelled_date_disappears_from_the_description(self):
        cal = FakeCalendar()
        state, _ = run(cal)
        items = [i for i in sync.parse_listing(LISTING) if not (i.title == "Orlando" and i.day.day == 30)]
        run(cal, state, productions(items))
        self.assertNotIn("30.12.2026", cal.patched[0][1]["description"])

    def test_own_edits_survive_when_the_website_did_not_change(self):
        cal = FakeCalendar()
        state, _ = run(cal)
        orlando = next(e for e in cal.events.values() if e["summary"].startswith("Orlando"))
        orlando["description"] = "meine Notizen"
        orlando["start"]["dateTime"] = "2026-12-04T19:00:00"
        run(cal, state)
        self.assertEqual(cal.patched, [])

    def test_entry_that_took_place_is_not_moved_but_keeps_listing_later_dates(self):
        cal = FakeCalendar()
        state, _ = run(cal)
        later = datetime(2026, 12, 20, 12, 0)
        items = [i for i in sync.parse_listing(LISTING) if not (i.title == "Orlando" and i.day.day == 4)]
        run(cal, state, productions(items), now=later)
        body = cal.patched[0][1]
        self.assertNotIn("start", body)
        self.assertIn("Mi 30.12.2026", body["description"])
        self.assertNotIn("Dieser Termin", body["description"])

    def test_deleted_entry_is_not_added_again(self):
        cal = FakeCalendar()
        state, _ = run(cal)
        gone = next(e["id"] for e in cal.inserted if e["summary"].startswith("Innocence"))
        del cal.events[gone]
        _, messages = run(cal, state)
        self.assertEqual(len(cal.inserted), 7)
        self.assertTrue(any("deleted" in m for m in messages))
        run(cal, state)
        self.assertEqual(len(cal.inserted), 7)

    def test_dismissed_productions_are_skipped(self):
        cal = FakeCalendar()
        run(cal, {"productions": {"22287|Babel": {"dismissed": True}}})
        self.assertEqual(len(cal.inserted), 6)
        self.assertFalse(any(e["summary"].startswith("Babel") for e in cal.inserted))

    def test_unlisted_production_is_never_deleted(self):
        cal = FakeCalendar()
        state, _ = run(cal)
        items = [i for i in sync.parse_listing(LISTING) if i.title != "Innocence"]
        _, messages = run(cal, state, productions(items))
        self.assertEqual(len(cal.events), 7)
        self.assertTrue(any("no longer on the website" in m for m in messages))

    def test_unreadable_production_page_leaves_description_alone(self):
        cal = FakeCalendar([old_orlando_event()])
        prods = productions()
        sync.reconcile(prods, {}, cal, {"productions": {}}, NOW, lambda m: None)
        self.assertNotIn("description", cal.patched[0][1])


if __name__ == "__main__":
    unittest.main()

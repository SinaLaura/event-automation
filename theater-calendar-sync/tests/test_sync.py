"""Run with:  python3 -m unittest discover -s theater-calendar-sync/tests"""

import copy
import os
import sys
import unittest
from dataclasses import replace
from datetime import date, datetime, time
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import sync_theater as sync  # noqa: E402

LISTING = (HERE / "listing_sample.html").read_text(encoding="utf-8")
ORLANDO_PAGE = (HERE / "program_orlando.html").read_text(encoding="utf-8")
CONCERT_PAGE = (HERE / "program_all_aboard.html").read_text(encoding="utf-8")  # a concert for children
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
    pages = {p.pid: sync.ProgramPage(["About " + p.title + "."], None, []) for p in prods}
    pages["22223"] = sync.parse_program_page(ORLANDO_PAGE)
    return pages


def run(cal, state=None, prods=None, now=NOW, months_ahead=24):
    """The sample reaches into July 2027: most tests look at all of it, so they use a wide window."""
    state = state if state is not None else {"productions": {}}
    prods = prods if prods is not None else productions()
    messages = []
    with mock.patch.object(sync, "MONTHS_AHEAD", months_ahead):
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
        self.assertEqual(len(items), 12)
        orlando = items[0]
        self.assertEqual((orlando.day, orlando.start, orlando.end), (date(2026, 12, 4), time(19, 30), time(21, 0)))
        self.assertEqual(orlando.stage, "Theater Heidelberg, Marguerre-Saal")
        self.assertEqual(orlando.info, "18:45 Introduction")  # the site has it twice (nested <p>), read once
        self.assertEqual(orlando.genre, "Dance (15+)")
        self.assertEqual(orlando.pid, "22223")
        self.assertTrue(orlando.international and not orlando.premiere and not orlando.cancelled)
        self.assertTrue(orlando.ticket_url.endswith("event=15824"))

    def test_special_cases(self):
        by_day = {(i.day, i.title): i for i in sync.parse_listing(LISTING)}
        schubert = by_day[(date(2027, 1, 29), "Mr. Schubert … a Winter’s Journey")]
        self.assertTrue(schubert.premiere)
        self.assertEqual(schubert.genre, "Dance (14+)")  # the real one is 12+; raised so it stays in the tests
        self.assertEqual(by_day[(date(2026, 12, 23), "Babel")].info, "18:45 Introduction · Christmas Special: 2 for 1")
        sneak = by_day[(date(2027, 2, 4), "Hausmarke Tanz – Sneak Preview")]
        self.assertEqual((sneak.stage, sneak.festival), ("Karlstorbahnhof", "Tanzbiennale Heidelberg"))
        self.assertEqual(by_day[(date(2027, 2, 20), "In-House Dance")].end, None)
        self.assertEqual(by_day[(date(2027, 5, 30), "Innocence")].remark, "Ticket sales start later")
        self.assertEqual(by_day[(date(2027, 5, 30), "Innocence")].ticket_url, "")
        self.assertEqual(by_day[(date(2027, 6, 21), "Fibonacci")].remark, "Ticket sales start later (from 1.1.)")
        self.assertIn("wine tasting", by_day[(date(2027, 4, 18), "The Rake’s Progress")].remark)
        self.assertFalse(by_day[(date(2027, 3, 3), "German only")].international)
        self.assertTrue(by_day[(date(2027, 3, 4), "Romeo and Juliet")].cancelled)

    def test_program_page(self):
        page = sync.parse_program_page(ORLANDO_PAGE)
        self.assertEqual(len(page.paragraphs), 2)
        self.assertTrue(page.paragraphs[0].startswith("Inspired by Virginia Woolf"))
        self.assertEqual(page.minutes, 90)
        self.assertEqual(page.info, [])  # the saved page has no info box

    def test_info_box(self):
        page = sync.parse_program_page(CONCERT_PAGE)
        self.assertEqual(page.info, ["in German without surtitles", "Location: Zwinger, Bühne 2", "Duration: 30 mins.",
                                     "DATES 5./6. December 2026", "Age recommendation: 0+"])
        self.assertEqual(page.minutes, 30)
        self.assertTrue(page.paragraphs[0].startswith("»Full speed ahead!«"))

    def test_labels_and_concerts(self):
        orlando = sync.parse_listing(LISTING)[0]
        self.assertIn("For an international audience", orlando.labels)
        self.assertFalse(orlando.concert or orlando.for_children)
        self.assertEqual(orlando.age, 15)
        concert = replace(orlando, genre="Concert", labels=[], international=False)
        self.assertTrue(concert.concert and not concert.for_children)
        self.assertTrue(replace(concert, labels=["For children and families"]).for_children)
        self.assertTrue(replace(concert, genre="Concert (10+)").for_children)  # school concerts carry no label
        self.assertTrue(replace(concert, genre="Concert (12+)").for_children)
        self.assertFalse(replace(concert, genre="Concert (14+)").for_children)

    def test_advertised_for_young_people_or_families(self):
        concert = replace(sync.parse_listing(LISTING)[0], genre="Concert", labels=[], international=False)
        for subtitle in ("Concert for Young People 2: Shostakovitch", "Family Concert 3",
                         "Funkelmusik 2 – Concert for tiny ears", "A play for children and families"):
            self.assertTrue(replace(concert, subtitle=subtitle).for_children, subtitle)
        for subtitle in ("Choral concert featuring the children’s and youth choir", "A concert for everyone"):
            self.assertFalse(replace(concert, subtitle=subtitle).for_children, subtitle)

    def test_grouping_keeps_only_international_and_not_cancelled(self):
        keys = {p.key for p in productions()}
        self.assertEqual(keys, {
            "22223|Orlando", "22253|Mr. Schubert … a Winter's Journey", "22256|In-House Dance",
            "22256|Hausmarke Tanz – Sneak Preview", "22287|Babel", "22194|The Rake's Progress", "22184|Innocence",
            "22255|Fibonacci"})
        orlando = next(p for p in productions() if p.pid == "22223")
        self.assertEqual([i.day for i in orlando.items], [date(2026, 12, 4), date(2026, 12, 30)])

    def test_grouping_adds_concerts_but_not_for_children(self):
        orlando = sync.parse_listing(LISTING)[0]
        concert = replace(orlando, title="Festivo", href="/en/programm/22408-festivo", genre="Concert",
                          labels=[], international=False)
        kids = replace(concert, title="All Aboard!", href="/en/programm/22503-all-aboard", genre="Concert (0+)",
                       labels=["For children and families"])
        keys = {p.key for p in productions(sync.parse_listing(LISTING) + [concert, concert, kids])}
        self.assertIn("22408|Festivo", keys)
        self.assertNotIn("22503|All Aboard!", keys)
        festivo = next(p for p in productions([concert, concert]))
        self.assertEqual(len(festivo.items), 1)  # listed on both pages: counted once

    def test_page_checks(self):
        with self.assertRaises(RuntimeError):
            sync.read_listing("<html><body>Wartungsarbeiten</body></html>")
        self.assertEqual(sync.read_listing('<div class="filter"><button class="js-filter__item"></button></div>'), [])
        with self.assertRaises(RuntimeError):  # concerts page that has no concerts on it
            sync.read_listing(LISTING, lambda item: item.concert, "concert")


class DescriptionTest(unittest.TestCase):
    def setUp(self):
        self.orlando = next(p for p in productions() if p.pid == "22223")
        self.page = sync.parse_program_page(ORLANDO_PAGE)

    def test_has_play_description_dates_and_links(self):
        text = sync.build_description(self.orlando, self.page, datetime(2026, 12, 4, 19, 30))
        self.assertIn("Inspired by Virginia Woolf", text)
        self.assertIn("Dance (15+) · World premiere · For an international audience · Marguerre-Saal", text)
        self.assertIn("This date: Fri 4 Dec 2026, 19:30–21:00 · 18:45 Introduction", text)
        self.assertIn("Other dates:\nWed 30 Dec 2026, 19:30–21:00", text)
        self.assertIn("Production page: https://www.theaterheidelberg.de/en/programm/22223-orlando", text)
        self.assertIn("Tickets for this date: ", text)
        self.assertIn("event=15824", text)
        self.assertNotIn("event=15826", text)

    def test_entry_that_already_took_place_lists_all_listed_dates(self):
        text = sync.build_description(self.orlando, self.page, datetime(2026, 11, 7, 19, 30))
        self.assertNotIn("This date", text)
        self.assertIn("Fri 4 Dec 2026", text)
        self.assertIn("Wed 30 Dec 2026", text)

    def test_info_box_goes_into_the_description(self):
        text = sync.build_description(self.orlando, sync.parse_program_page(CONCERT_PAGE), datetime(2026, 12, 4, 19, 30))
        self.assertIn("Info\nin German without surtitles\nLocation: Zwinger, Bühne 2\nDuration: 30 mins.", text)

    def test_too_short(self):
        orlando = self.orlando  # 19:30-21:00 on the listing
        self.assertFalse(sync.too_short(orlando, 30))  # the listed times win over the production page
        short = sync.Production(orlando.key, orlando.pid, orlando.title, orlando.href,
                                [replace(i, end=time(20, 0)) for i in orlando.items])
        self.assertTrue(sync.too_short(short, None))
        no_end = sync.Production(orlando.key, orlando.pid, orlando.title, orlando.href,
                                 [replace(i, end=None) for i in orlando.items])
        self.assertTrue(sync.too_short(no_end, 30))
        self.assertFalse(sync.too_short(no_end, 45))
        self.assertFalse(sync.too_short(no_end, None))  # unknown length: added

    def test_concert_hall_address(self):
        self.assertEqual(sync.location_of("Konzerthaus Stadthalle Heidelberg, Ballsaal"),
                         "Konzerthaus Stadthalle Heidelberg, Ballsaal, Neckarstaden 24, 69117 Heidelberg")

    def test_end_time(self):
        innocence = next(p for p in productions() if p.pid == "22184")
        start, end = sync.slot_of(innocence, 165)
        self.assertEqual((end - start).seconds // 60, 165)
        self.assertEqual((sync.slot_of(innocence, None)[1] - start).seconds // 60, sync.DEFAULT_MINUTES)


class ReconcileTest(unittest.TestCase):
    def test_adds_new_productions_with_guest_and_silent_reminders(self):
        cal = FakeCalendar()
        with mock.patch.dict(os.environ, {"INVITE_EMAILS": "friend@example.com, other@example.com"}):
            state, _ = run(cal)
        self.assertEqual(len(cal.inserted), 8)
        orlando = next(e for e in cal.inserted if e["summary"].startswith("Orlando"))
        self.assertEqual(orlando["start"]["dateTime"], "2026-12-04T19:30:00")
        self.assertEqual(orlando["end"]["dateTime"], "2026-12-04T21:00:00")
        self.assertEqual([a["email"] for a in orlando["attendees"]], ["friend@example.com", "other@example.com"])
        self.assertEqual(orlando["reminders"]["overrides"], sync.REMINDERS)
        self.assertIn("Inspired by Virginia Woolf", orlando["description"])
        schubert = next(e for e in cal.inserted if e["summary"].startswith("Mr. Schubert"))
        self.assertTrue(schubert["summary"].endswith("(Theater Heidelberg) – Premiere"))
        self.assertTrue(schubert["location"].startswith("Alter Saal, Theater Heidelberg"))
        sneak = next(e for e in cal.inserted if "Sneak Preview" in e["summary"])
        self.assertIn("Karlstorbahnhof", sneak["location"])
        self.assertEqual(len(state["productions"]), 8)

    def test_no_guests_without_the_secret(self):
        cal = FakeCalendar()
        with mock.patch.dict(os.environ, {"INVITE_EMAILS": ""}):
            run(cal)
        self.assertFalse(any("attendees" in e for e in cal.inserted))

    def test_second_run_changes_nothing(self):
        cal = FakeCalendar()
        state, _ = run(cal)
        run(cal, state)
        self.assertEqual(len(cal.inserted), 8)
        self.assertEqual(cal.patched, [])

    def test_takes_over_old_entry_but_only_changes_description(self):
        cal = FakeCalendar([old_orlando_event()])
        state, messages = run(cal)
        self.assertEqual(len(cal.inserted), 7)  # Orlando is not added a second time
        event_id, body = cal.patched[0]
        self.assertEqual(event_id, "old-orlando")
        self.assertEqual(set(body), {"description", "extendedProperties"})
        self.assertIn("Inspired by Virginia Woolf", body["description"])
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
        self.assertIn("Fri 8 Jan 2027", cal.patched[0][1]["description"])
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
        self.assertIn("This date: Thu 3 Dec 2026", body["description"])
        self.assertIn("Fri 4 Dec 2026", body["description"])

    def test_cancelled_date_disappears_from_the_description(self):
        cal = FakeCalendar()
        state, _ = run(cal)
        items = [i for i in sync.parse_listing(LISTING) if not (i.title == "Orlando" and i.day.day == 30)]
        run(cal, state, productions(items))
        self.assertNotIn("30 Dec 2026", cal.patched[0][1]["description"])

    def test_own_edits_survive_when_the_website_did_not_change(self):
        cal = FakeCalendar()
        state, _ = run(cal)
        orlando = next(e for e in cal.events.values() if e["summary"].startswith("Orlando"))
        orlando["description"] = "my own notes"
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
        self.assertIn("Wed 30 Dec 2026", body["description"])
        self.assertNotIn("This date", body["description"])

    def move_orlando_by_hand(self, cal, day):
        orlando = next(e for e in cal.events.values() if e["summary"].startswith("Orlando"))
        orlando["start"]["dateTime"] = f"{day}T19:30:00"
        orlando["end"]["dateTime"] = f"{day}T21:00:00"
        return orlando

    def test_entry_moved_by_hand_to_a_later_date_stays_there(self):
        cal = FakeCalendar()
        state, _ = run(cal)
        orlando = self.move_orlando_by_hand(cal, "2026-12-30")  # not interested in 4 Dec, maybe in 30 Dec
        cal.patched.clear()
        run(cal, state)
        self.assertTrue(all("start" not in body for _, body in cal.patched))
        self.assertEqual(orlando["start"]["dateTime"], "2026-12-30T19:30:00")
        self.assertIn("This date: Wed 30 Dec 2026", orlando["description"])
        self.assertIn("Other dates:\nFri 4 Dec 2026", orlando["description"])
        self.assertIn("event=15826", orlando["description"])  # tickets for 30 Dec
        self.assertEqual(state["productions"]["22223|Orlando"]["skipped"], ["2026-12-04T19:30"])

    def with_orlando_on(self, *days):
        items = sync.parse_listing(LISTING)
        first = next(i for i in items if i.title == "Orlando")
        return productions(items + [replace(first, day=day) for day in days])

    def test_new_date_before_the_one_i_moved_to_takes_the_entry(self):
        # dates on the 4th and 30th; I move the entry to the 30th; then the 20th is added: the entry goes there
        cal = FakeCalendar()
        state, _ = run(cal)
        orlando = self.move_orlando_by_hand(cal, "2026-12-30")
        run(cal, state)
        run(cal, state, self.with_orlando_on(date(2026, 12, 20), date(2027, 1, 8)))
        self.assertEqual(orlando["start"]["dateTime"], "2026-12-20T19:30:00")
        self.assertIn("This date: Sun 20 Dec 2026", orlando["description"])
        self.assertIn("Wed 30 Dec 2026", orlando["description"])
        self.assertIn("Fri 8 Jan 2027", orlando["description"])
        cal.patched.clear()
        run(cal, state, self.with_orlando_on(date(2026, 12, 20), date(2027, 1, 8)))
        self.assertEqual(cal.patched, [])  # and it stays there, never back to the skipped 4th

    def test_new_date_added_before_the_script_saw_my_move(self):
        cal = FakeCalendar()
        state, _ = run(cal)
        orlando = self.move_orlando_by_hand(cal, "2026-12-30")
        run(cal, state, self.with_orlando_on(date(2026, 12, 20)))  # the 20th is new: I could not have skipped it
        self.assertEqual(orlando["start"]["dateTime"], "2026-12-20T19:30:00")

    def test_a_later_date_does_not_move_the_entry(self):
        cal = FakeCalendar()
        state, _ = run(cal)
        orlando = self.move_orlando_by_hand(cal, "2026-12-30")
        run(cal, state)
        run(cal, state, self.with_orlando_on(date(2027, 1, 8)))
        self.assertEqual(orlando["start"]["dateTime"], "2026-12-30T19:30:00")

    def test_original_date_passing_does_not_move_an_entry_moved_by_hand(self):
        cal = FakeCalendar()
        state, _ = run(cal)
        self.move_orlando_by_hand(cal, "2026-12-30")
        run(cal, state)
        items = [i for i in sync.parse_listing(LISTING) if not (i.title == "Orlando" and i.day.day == 4)]
        cal.patched.clear()
        run(cal, state, productions(items), now=datetime(2026, 12, 10, 12, 0))
        self.assertTrue(all("start" not in body for _, body in cal.patched))

    def test_date_moved_to_is_cancelled_is_reported(self):
        cal = FakeCalendar()
        state, _ = run(cal)
        orlando = self.move_orlando_by_hand(cal, "2026-12-30")
        run(cal, state)
        items = [i for i in sync.parse_listing(LISTING) if not (i.title == "Orlando" and i.day.day == 30)]
        _, messages = run(cal, state, productions(items))
        self.assertEqual(orlando["start"]["dateTime"], "2026-12-30T19:30:00")  # not back to the skipped 4th
        self.assertTrue(any("on 30.12.2026, which is not listed" in m for m in messages))

    def test_deleted_entry_is_not_added_again(self):
        cal = FakeCalendar()
        state, _ = run(cal)
        gone = next(e["id"] for e in cal.inserted if e["summary"].startswith("Innocence"))
        del cal.events[gone]
        _, messages = run(cal, state)
        self.assertEqual(len(cal.inserted), 8)
        self.assertTrue(any("deleted" in m for m in messages))
        run(cal, state)
        self.assertEqual(len(cal.inserted), 8)

    def test_dismissed_productions_are_skipped(self):
        cal = FakeCalendar()
        run(cal, {"productions": {"22287|Babel": {"dismissed": True}}})
        self.assertEqual(len(cal.inserted), 7)
        self.assertFalse(any(e["summary"].startswith("Babel") for e in cal.inserted))

    def test_unlisted_production_is_never_deleted(self):
        cal = FakeCalendar()
        state, _ = run(cal)
        items = [i for i in sync.parse_listing(LISTING) if i.title != "Innocence"]
        _, messages = run(cal, state, productions(items))
        self.assertEqual(len(cal.events), 8)
        self.assertTrue(any("no longer on the website" in m for m in messages))

    def test_takes_over_old_entries_with_german_titles(self):
        def old(event_id, title, link):
            return {"id": event_id, "status": "confirmed", "summary": title + " (Theater Heidelberg) – Premiere",
                    "description": "Old text.\n\nhttps://www.theaterheidelberg.de/de/programm/" + link,
                    "start": {"dateTime": "2027-02-19T20:00:00+01:00"}, "end": {"dateTime": "2027-02-19T22:00:00+01:00"}}
        cal = FakeCalendar([old("old-tanz", "Hausmarke Tanz", "22256-hausmarke-tanz"),
                            old("old-schubert", "Herr Schubert … eine Winterreise", "22253-herr-schubert-eine-winterreise")])
        state, _ = run(cal)
        self.assertEqual(len(cal.inserted), 6)  # neither is added a second time; the Sneak Preview is
        self.assertEqual(state["productions"]["22256|In-House Dance"]["event_id"], "old-tanz")
        self.assertEqual(state["productions"]["22253|Mr. Schubert … a Winter's Journey"]["event_id"], "old-schubert")
        self.assertNotEqual(state["productions"]["22256|Hausmarke Tanz – Sneak Preview"]["event_id"], "old-tanz")
        self.assertEqual(cal.events["old-tanz"]["summary"], "In-House Dance (Theater Heidelberg)")  # the sample has no premiere date
        self.assertNotIn("start", dict(cal.patched)["old-tanz"])  # the time is never changed on take-over

    def test_new_entries_only_two_months_ahead(self):
        cal = FakeCalendar()
        state, messages = run(cal, months_ahead=sync.MONTHS_AHEAD)  # now: 3 Dec 2026, so up to 3 Feb 2027
        self.assertEqual(sorted(e["summary"].split(" (")[0] for e in cal.inserted),
                         ["Babel", "Mr. Schubert … a Winter’s Journey", "Orlando"])
        self.assertTrue(any("not yet, more than 2 months ahead: Innocence" in m for m in messages))
        self.assertNotIn("22184|Innocence", state["productions"])  # not remembered: it comes later
        run(cal, state, now=datetime(2027, 4, 1, 12, 0), months_ahead=sync.MONTHS_AHEAD)
        self.assertIn("22184|Innocence", state["productions"])

    def test_entries_that_exist_are_updated_however_far_ahead(self):
        cal = FakeCalendar()
        state, _ = run(cal)
        items = sync.parse_listing(LISTING)
        fibonacci = next(i for i in items if i.title == "Fibonacci")
        items.append(replace(fibonacci, day=date(2027, 7, 1)))
        run(cal, state, productions(items), months_ahead=sync.MONTHS_AHEAD)
        self.assertIn("Thu 1 Jul 2027", cal.patched[0][1]["description"])

    def test_months_later(self):
        self.assertEqual(sync.months_later(datetime(2026, 12, 3, 12), 2), datetime(2027, 2, 3, 12))
        self.assertEqual(sync.months_later(datetime(2026, 12, 31), 2), datetime(2027, 2, 28))

    def test_short_production_is_skipped(self):
        cal = FakeCalendar()
        items = [replace(i, end=time(19, 50)) if i.title == "Babel" else i for i in sync.parse_listing(LISTING)]
        _, messages = run(cal, prods=productions(items))
        self.assertEqual(len(cal.inserted), 7)
        self.assertTrue(any("shorter than 45 minutes: Babel" in m for m in messages))

    def test_unreadable_production_page_leaves_description_alone(self):
        cal = FakeCalendar([old_orlando_event()])
        prods = productions()
        sync.reconcile(prods, {}, cal, {"productions": {}}, NOW, lambda m: None)
        self.assertNotIn("description", cal.patched[0][1])


class GoogleCalendarTest(unittest.TestCase):
    def setUp(self):
        self.cal = object.__new__(sync.GoogleCalendar)  # skips the login in __init__
        self.cal.base = "https://example.invalid/events"
        self.cal.session = mock.Mock()
        self.cal.session.request.return_value.status_code = 200
        self.cal.session.request.return_value.json.return_value = {"id": "x"}

    def test_new_entries_invite_the_guests(self):
        self.cal.insert_event({"summary": "Orlando"})
        self.assertEqual(self.cal.session.request.call_args.kwargs["params"], {"sendUpdates": "all"})

    def test_changes_send_no_mail(self):
        self.cal.patch_event("abc", {"description": "new text"})
        self.assertEqual(self.cal.session.request.call_args.kwargs["params"], {"sendUpdates": "none"})


if __name__ == "__main__":
    unittest.main()

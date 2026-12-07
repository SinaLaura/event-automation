# event-automation

> This is a public copy of my private `personal-scripts` repository, made in December 2026 for a job application. The history was rewritten for the copy, so the commits here don't show how the code developed over time. Personal details (calendar, guest addresses, mail settings) are kept in repository secrets, not in the code. The scheduled Actions run from the private original; this copy is a snapshot.

Three small scripts that automate events I care about. Each one runs on a schedule as a GitHub Action, reads a public website, and does something only when it needs to: it updates a calendar, sends an email, or opens an issue. Each script keeps what it remembers in a JSON file inside this repo. The Action commits that file back after each run, so no server or database is needed.

| Script | Runs | What it does |
| --- | --- | --- |
| [Theater calendar sync](#theater-calendar-sync) | every Monday | Keeps my Google Calendar in sync with the English-friendly program of Theater Heidelberg |
| [BennyGo event reminder](#bennygo-event-reminder) | every morning | Emails me when a new "GO night" is posted on Meetup, or when one changes |
| [Sweet Home event post reminder](#sweet-home-event-post-reminder) | every morning | Opens an issue as a reminder if the next "Sweet Home" event isn't posted on Meetup yet |

## Theater calendar sync

`theater-calendar-sync/sync_theater.py`, workflow `.github/workflows/theater-calendar-sync.yml`

### What it does

- It reads two filtered views of the [Theater Heidelberg calendar](https://www.theaterheidelberg.de/en/kalender?f[]=24036): events "For an international audience" and [concerts](https://www.theaterheidelberg.de/en/kalender?f[]=23845). Concerts are rarely labelled for an international audience, but most need no German, so they come from their own filter.
- It groups the performances by production. Each production gets **one** calendar entry, on its first date.
- The entry's description has the play's description, the "Info" box of the production page (language, location, duration, age recommendation), all further dates and the link to the production page.
- New entries invite a friend. The guest addresses are kept in a secret, not in the code.
- Entries that already exist are updated when dates are added, moved or cancelled.
- Everything is read from the English version of the site, so titles and descriptions are in English.

### What it leaves out

- Events for children, families or young people: labelled "For children and families", recommended for under-14-year-olds, or advertised "for young people" or as a "Family Concert".
- Events shorter than 45 minutes.
- Productions I never want, marked `"dismissed": true` in `theater-calendar-sync/state.json`.

### When it adds entries

A new entry is only made once the production's first date is at most two months ahead. So a new season arrives a few entries (and invitations) per week instead of all at once. Entries that already exist are kept up to date however far ahead they are.

### My own changes win

- It never deletes anything. If I delete an entry myself, it is not added again.
- If I move an entry to a later performance myself (because the earlier one doesn't suit me), the performances I passed over are remembered as skipped. The entry stays on my date, and only moves again if a new, earlier performance is added.
- Entries that I already had from an earlier import are recognised by the production link in their description and taken over, instead of being added a second time.

### Design decisions

- **State in a JSON file, not a database.** `state.json` records which calendar entry belongs to which production and which dates were skipped. It is small, easy to read in a diff, and the Action commits it after each run.
- **Safe by default.** A run started by hand only reports what it would change (see the run's summary), unless "Only report" is unticked. The weekly run writes to the calendar, but it never deletes anything.
- **Stop instead of guessing.** If the website looks different from what the script expects (for example, no performance carries the expected label), the script stops with an error instead of syncing wrong data. If one production page can't be read, it skips that production and carries on with the others.
- **Email on failure.** If a run fails, a last step emails me the link to the log (`.github/scripts/mail_failure.py`, using the same mail secrets as BennyGo). To check that the email arrives, start the workflow by hand with "test_alert" ticked: it fails on purpose and syncs nothing.
- **Few dependencies.** The script uses only the Python standard library, plus `google-auth` and `requests` to talk to Google Calendar.
- **Tests without the internet.** The tests use saved copies of the theater's pages (`theater-calendar-sync/tests/*.html`) and a fake calendar, so they don't depend on the live website or on my Google account.

### Setting up Google access (once)

The Action edits the calendar as me, because only that way it can invite guests.

1. In the [Google Cloud console](https://console.cloud.google.com/), create a project and enable the **Google Calendar API**.
2. Under **APIs & Services → OAuth consent screen**: choose user type *External*, add my Google account as a test user, then press **Publish app**. If it stays in "Testing", the access expires after 7 days. Google then warns that the app is unverified; for my own use that is fine.
3. Under **Credentials**, create an **OAuth client ID** of type *Desktop app* and download the JSON file.
4. On my computer: `pip install google-auth-oauthlib`, then `python theater-calendar-sync/authorize_google.py client_secret.json`. It opens a browser and prints three values.
5. Add these repository secrets (Settings → Secrets and variables → Actions): `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN` and `GOOGLE_CALENDAR_ID` (my Gmail address). Optional: `INVITE_EMAILS`, the guests of new entries, comma-separated.
6. Start **Actions → Theater calendar sync → Run workflow**. By hand it only reports what it would do. Run it again with "Only report" unticked to really change the calendar.

## BennyGo event reminder

`bennygo-event-reminder/check_go_night.py`, workflow `.github/workflows/bennygo-event-reminder.yml`

Every morning it checks the Heidelberger Spieletreff Meetup group for upcoming "GO night" events. When a new one is posted, it emails me the registration link and what differs from the previous GO night. It also emails me when an event I was already told about changes, is cancelled or disappears. If nothing is new, it sends nothing.

What it has already mailed is remembered in `bennygo-event-reminder/seen.json`.

It uses these repository secrets (Settings → Secrets and variables → Actions):

- `SMTP_USER`: the Gmail address to send from
- `SMTP_PASSWORD`: a Gmail [app password](https://myaccount.google.com/apppasswords) (needs 2-step verification)
- `MAIL_TO`: where the mail should go (can be the same address)

## Sweet Home event post reminder

`sweet-home-event-post-reminder/check_sweet_home.py`, workflow `.github/workflows/sweet-home-event-post-reminder.yml`

Every morning it checks whether an upcoming "Sweet Home" event is posted in the Heidelberg Events Meetup group. If none is, it opens an issue that tags me (so GitHub sends one email), with a link to the last Sweet Home event to copy. The issue closes by itself once the next event is on Meetup.

It needs no secrets.

## Running locally

The Actions use Python 3.12.

```sh
# Theater sync: only report what would change.
# Without the Google secrets it pretends the calendar is empty.
python3 theater-calendar-sync/sync_theater.py --dry-run

# BennyGo: check without sending mail
python3 bennygo-event-reminder/check_go_night.py --dry-run

# Sweet Home: exit code 0 = an event is posted, 3 = none
python3 sweet-home-event-post-reminder/check_sweet_home.py

# Tests
python3 -m unittest discover -s theater-calendar-sync/tests
python3 -m unittest discover -s .github/scripts
```

The tests also run on GitHub for every pull request and every push to `main` (workflow "Tests"), together with a check that all scripts compile.

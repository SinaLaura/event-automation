# personal-scripts

Small personal automation scripts, one folder each.

## BennyGo event reminder

Every morning a GitHub Action checks the Heidelberger Spieletreff Meetup group for upcoming "GO night" events. It emails me the registration link when a new one is posted, with what differs from the previous GO night. It also emails me when an event I was already mailed about changes, is cancelled or disappears. If nothing is new, it sends nothing.

What it has already mailed is remembered in `bennygo-event-reminder/seen.json`.

Uses these repository secrets (Settings → Secrets and variables → Actions):

- `SMTP_USER`: the Gmail address to send from
- `SMTP_PASSWORD`: a Gmail [app password](https://myaccount.google.com/apppasswords) (needs 2-step verification on)
- `MAIL_TO`: where the mail should go (can be the same address)

Test run without sending mail: `python3 bennygo-event-reminder/check_go_night.py --dry-run`

## Sweet Home event post reminder

Every morning a GitHub Action checks whether an upcoming "Sweet Home" event is posted in the Heidelberg Events Meetup group. If none is, it opens an issue that tags me (so GitHub sends one email) with a link to the last Sweet Home event to copy. The issue closes by itself once the next event is on Meetup.

No secrets needed. Test run: `python3 sweet-home-event-post-reminder/check_sweet_home.py` (exit code 0 = an event is posted, 3 = none).

## Theater calendar sync

Every Monday a GitHub Action reads the [Theater Heidelberg calendar](https://www.theaterheidelberg.de/en/kalender?f[]=24036) filtered to "For an international audience", and its [concerts](https://www.theaterheidelberg.de/en/kalender?f[]=23845), and keeps my Google Calendar in sync. Concerts are rarely labelled for an international audience, but most need no German, so they are read from their own filter. Events for children, families or young people (labelled "For children and families", recommended for under 14-year-olds, or advertised "for young people" or as a "Family Concert") and events shorter than 45 minutes are left out. Each production gets one entry on its first date. New entries are only made once that first date is at most two months ahead, so a new season arrives a few entries (and invitations) per week instead of all at once; entries that exist are kept up to date however far ahead they are. The description has the play's description, the "Info" box of the production page (language, location, duration, age recommendation), all further dates and the link to the production page. New productions are added and a friend is invited (the guest addresses are kept in a secret, not in the code). Entries I already have are updated when dates are added, moved or cancelled. Everything is read from the English version of the site, so titles and descriptions are in English.

It never deletes anything. If I delete an entry myself, it is not added again. If I move an entry to a later performance myself (because the earlier one doesn't suit me), the performances I passed over are remembered as skipped: the entry stays on my date, and only moves again if a new performance is added before it. A production that should never be added is set to `"dismissed": true` in `theater-calendar-sync/state.json` (Europera 5 is, at the start). Entries made by an earlier import are recognised by the production link in their description; on that first take-over only the title (now English) and the description change. The old entries have German titles, so they are matched by the production link.

What it remembers is kept in `theater-calendar-sync/state.json`.

If a run fails (for example because the theater changed its website and the script stopped on purpose), a last step emails me the link to the log (`.github/scripts/mail_failure.py`, using the same mail secrets as BennyGo). To check that the email arrives, start the workflow by hand with "test_alert" ticked: it fails on purpose and syncs nothing.

### Setting up Google access (once)

The Action edits the calendar as me, because only that way it can invite guests.

1. In the [Google Cloud console](https://console.cloud.google.com/) create a project and enable the **Google Calendar API**.
2. Under **APIs & Services → OAuth consent screen**: user type *External*, add my Google account as a test user, then press **Publish app**. If it stays in "Testing", the access expires after 7 days. Google then warns that the app is unverified; for my own use that is fine.
3. Under **Credentials** create an **OAuth client ID** of type *Desktop app* and download the JSON file.
4. On my computer: `pip install google-auth-oauthlib`, then `python theater-calendar-sync/authorize_google.py client_secret.json`. It opens a browser and prints three values.
5. Add these repository secrets (Settings → Secrets and variables → Actions): `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN` and `GOOGLE_CALENDAR_ID` (my Gmail address). Optional: `INVITE_EMAILS`, the guests of new entries, comma separated.
6. Start **Actions → Theater calendar sync → Run workflow**. By hand it only reports what it would do (see the run's summary). Run it again with "Only report" unticked to really change the calendar.

Test run on my computer without changing anything: `python3 theater-calendar-sync/sync_theater.py --dry-run`. Without the secrets it pretends the calendar is empty. Tests: `python3 -m unittest discover -s theater-calendar-sync/tests`. They also run on GitHub for every pull request and every push to `main` (workflow "Tests"), together with a check that all scripts compile.

# personal-scripts

Small personal automation scripts, one folder each.

## BennyGo event reminder

Every morning a GitHub Action checks the Heidelberger Spieletreff Meetup group for upcoming events with "GO night" in the title. It emails me when:

- **a new GO night is posted:** date, registration link, and what is different from the previous GO night (weekday, time, title, description);
- **a GO night I was already mailed about changes:** what changed (date, time, title, description), plus a note if it is cancelled or no longer listed.

Everything it remembers is in `bennygo-event-reminder/seen.json`. When nothing is new or changed, no mail is sent.

### What the mails look like

A new GO night (subject `BennyGo event reminder: new GO night`):

```
NEW: GO night Dec
Friday, 03 December 2027, 19:00
Register: https://www.meetup.com/heidelberger-spieletreff/events/…

Compared with the previous GO night (Friday, 05 November 2027):
- Time: 18:30-21:30 -> 19:00-22:00
- Description changed:
    -Cafe Roma
    +Cafe Verona
```

- If nothing differs from the previous GO night, the comparison is just `- nothing different`. The date is never compared.
- For the very first GO night it says there is no earlier one on record to compare with.
- The comparison covers title, weekday, start and end time, and description, so a month in the title shows up as a change.
- Several new events on the same day go into one mail, separated by `----`.

A change to an event I was already mailed about (subject `BennyGo event reminder: GO night updated`, `cancelled` or `removed`):

```
UPDATED: GO night Nov
Friday, 05 November 2027, 19:00
https://www.meetup.com/heidelberger-spieletreff/events/…

What changed:
- Time: 18:30-21:30 -> 19:00-21:30
```

Cancelled events show `Status: active -> cancelled`. An event that disappears from the group before it takes place gets a "no longer listed" note. Past events never trigger mails.

Setup: add three repository secrets under **Settings → Secrets and variables → Actions**:

- `SMTP_USER`: the Gmail address to send from
- `SMTP_PASSWORD`: a Gmail [app password](https://myaccount.google.com/apppasswords) (needs 2-step verification on)
- `MAIL_TO`: where the mail should go (can be the same address)

Test run without sending mail: `python3 bennygo-event-reminder/check_go_night.py --dry-run`

## Sweet Home event post reminder

Every morning a GitHub Action checks whether an upcoming "Sweet Home" event is posted in the Heidelberg Events Meetup group. If none is, it opens an issue that tags me (so GitHub sends one email) with a link to the last Sweet Home event to copy. The issue closes by itself once the next event is on Meetup.

No secrets needed: it uses the built-in GitHub token. Test run without GitHub: `python3 sweet-home-event-post-reminder/check_sweet_home.py` (exit code 0 = an event is posted, 3 = none).

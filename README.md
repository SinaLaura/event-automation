# personal-scripts

Small personal automation scripts, one folder each.

## BennyGo event reminder

Every morning a GitHub Action checks the Heidelberger Spieletreff Meetup group for upcoming "GO night" events. It emails me the registration link when a new one is posted, with what differs from the previous GO night. It also emails me when an event I was already mailed about changes, is cancelled or disappears. If nothing is new, it sends nothing.

What it has already mailed is remembered in `bennygo-event-reminder/seen.json`.

Setup: add three repository secrets under **Settings → Secrets and variables → Actions**:

- `SMTP_USER`: the Gmail address to send from
- `SMTP_PASSWORD`: a Gmail [app password](https://myaccount.google.com/apppasswords) (needs 2-step verification on)
- `MAIL_TO`: where the mail should go (can be the same address)

Test run without sending mail: `python3 bennygo-event-reminder/check_go_night.py --dry-run`

## Sweet Home event post reminder

Every morning a GitHub Action checks whether an upcoming "Sweet Home" event is posted in the Heidelberg Events Meetup group. If none is, it opens an issue that tags me (so GitHub sends one email) with a link to the last Sweet Home event to copy. The issue closes by itself once the next event is on Meetup.

No secrets needed. Test run: `python3 sweet-home-event-post-reminder/check_sweet_home.py` (exit code 0 = an event is posted, 3 = none).

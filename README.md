# personal-scripts

Small personal automation scripts, one folder each.

## BennyGo

Every morning a GitHub Action checks the Heidelberger Spieletreff Meetup group for upcoming events with "GO night" in the title. It emails me when:

- **a new GO night is posted:** date, registration link, and what is different from the previous GO night (weekday, time, title, description);
- **a GO night I was already mailed about changes:** what changed (date, time, title, description), plus a note if it is cancelled or no longer listed.

Everything it remembers is in `bennygo/seen.json`. Nothing is sent when nothing changed.

Setup: add three repository secrets under **Settings → Secrets and variables → Actions**:

- `SMTP_USER`: the Gmail address to send from
- `SMTP_PASSWORD`: a Gmail [app password](https://myaccount.google.com/apppasswords) (needs 2-step verification on)
- `MAIL_TO`: where the mail should go (can be the same address)

Test run without sending mail: `python3 bennygo/check_go_night.py --dry-run`

## sweet-home-reminder

Every morning a GitHub Action checks whether an upcoming "Sweet Home" event is posted in the Heidelberg Events Meetup group. If none is, it opens an issue that tags me (so GitHub sends one email) with a link to the last Sweet Home event to copy. The issue closes by itself once the next event is on Meetup.

No secrets needed: it uses the built-in GitHub token. Test run without GitHub: `python3 sweet-home-reminder/check_sweet_home.py` (exit code 0 = an event is posted, 3 = none).

# personal-scripts

Small personal automation scripts, one folder each.

## go-night-watcher

Every morning a GitHub Action checks the Heidelberger Spieletreff Meetup group for an upcoming event with "GO night" in the title. If there is a new one, it emails the date and registration link. Events already mailed are remembered in `go-night-watcher/seen.json`.

Setup: add three repository secrets under **Settings → Secrets and variables → Actions**:

- `SMTP_USER`: the Gmail address to send from
- `SMTP_PASSWORD`: a Gmail [app password](https://myaccount.google.com/apppasswords) (needs 2-step verification on)
- `MAIL_TO`: where the mail should go (can be the same address)

Test run without sending mail: `python3 go-night-watcher/check_go_night.py --dry-run`

## sweet-home-reminder

Every morning a GitHub Action checks whether an upcoming "Sweet Home" event is posted in the Heidelberg Events Meetup group. If none is, it opens an issue that tags me (so GitHub sends one email) with a link to the last Sweet Home event to copy. The issue closes by itself once the next event is on Meetup.

No secrets needed: it uses the built-in GitHub token. Test run without GitHub: `python3 sweet-home-reminder/check_sweet_home.py` (exit code 0 = an event is posted, 3 = none).

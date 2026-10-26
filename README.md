# personal-scripts

Small personal automation scripts, one folder each.

## go-night-watcher

Every morning a GitHub Action checks the Heidelberger Spieletreff Meetup group for an upcoming event with "GO night" in the title. If there is a new one, it emails the date and registration link. Events already mailed are remembered in `go-night-watcher/seen.json`.

Setup: add three repository secrets under **Settings → Secrets and variables → Actions**:

- `SMTP_USER`: the Gmail address to send from
- `SMTP_PASSWORD`: a Gmail [app password](https://myaccount.google.com/apppasswords) (needs 2-step verification on)
- `MAIL_TO`: where the mail should go (can be the same address)

Test run without sending mail: `python3 go-night-watcher/check_go_night.py --dry-run`

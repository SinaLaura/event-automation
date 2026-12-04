"""
Emails me that a workflow run failed, with the link to its log.

A workflow calls it as its last step with `if: failure()`, so it only runs when an earlier step failed
(for example: the theater changed its website and the script stopped, or Google refused the login).
Without it I would only find out from GitHub's own notification, which is easy to miss.

Uses the same mail secrets as BennyGo:
  SMTP_USER      the Gmail address to send from
  SMTP_PASSWORD  a Gmail app password
  MAIL_TO        where to send the alert
GitHub sets GITHUB_WORKFLOW, GITHUB_SERVER_URL, GITHUB_REPOSITORY, GITHUB_RUN_ID and GITHUB_EVENT_NAME itself.
"""

import os
import smtplib
import sys
from email.message import EmailMessage

SETTINGS = ("SMTP_USER", "SMTP_PASSWORD", "MAIL_TO")


def alert_text(env) -> tuple[str, str]:
    """Subject and body of the alert, from the run's environment variables."""
    workflow = env.get("GITHUB_WORKFLOW", "A workflow")
    url = f"{env.get('GITHUB_SERVER_URL', 'https://github.com')}/{env.get('GITHUB_REPOSITORY', '')}" \
          f"/actions/runs/{env.get('GITHUB_RUN_ID', '')}"
    started = {"schedule": "the weekly schedule", "workflow_dispatch": "a start by hand"}.get(
        env.get("GITHUB_EVENT_NAME", ""), env.get("GITHUB_EVENT_NAME", "an unknown trigger"))
    subject = f"Failed: {workflow}"
    body = (f"The run of \"{workflow}\" (started by {started}) failed.\n\n"
            f"Log: {url}\n\n"
            "Open the log and look for the first red step. If the website changed, the script stops on purpose "
            "instead of writing wrong entries.\n")
    return subject, body


def main() -> int:
    missing = [name for name in SETTINGS if not os.environ.get(name)]
    if missing:
        print(f"Cannot send the failure alert, missing: {', '.join(missing)}")
        return 1
    subject, body = alert_text(os.environ)
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = os.environ["SMTP_USER"]
    message["To"] = os.environ["MAIL_TO"]
    message.set_content(body)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as server:
        server.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        server.send_message(message)
    print(f"Failure alert sent: {subject}")  # no address in the log
    return 0


if __name__ == "__main__":
    sys.exit(main())

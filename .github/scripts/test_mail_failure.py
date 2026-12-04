"""Run with:  python3 -m unittest discover -s .github/scripts"""

import unittest
from unittest import mock

import mail_failure


class MailFailureTest(unittest.TestCase):
    ENV = {"GITHUB_WORKFLOW": "Theater calendar sync", "GITHUB_SERVER_URL": "https://github.com",
           "GITHUB_REPOSITORY": "owner/repo", "GITHUB_RUN_ID": "123", "GITHUB_EVENT_NAME": "schedule"}

    def test_alert_names_the_workflow_and_links_the_log(self):
        subject, body = mail_failure.alert_text(self.ENV)
        self.assertEqual(subject, "Failed: Theater calendar sync")
        self.assertIn("https://github.com/owner/repo/actions/runs/123", body)
        self.assertIn("the weekly schedule", body)

    def test_missing_settings_send_nothing(self):
        with mock.patch.dict("os.environ", {"SMTP_USER": "", "SMTP_PASSWORD": "", "MAIL_TO": ""}), \
                mock.patch("smtplib.SMTP_SSL") as smtp:
            self.assertEqual(mail_failure.main(), 1)
        smtp.assert_not_called()

    def test_sends_one_mail(self):
        env = {**self.ENV, "SMTP_USER": "me@example.com", "SMTP_PASSWORD": "x", "MAIL_TO": "me@example.com"}
        with mock.patch.dict("os.environ", env), mock.patch("smtplib.SMTP_SSL") as smtp:
            self.assertEqual(mail_failure.main(), 0)
        sent = smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
        self.assertEqual(sent["Subject"], "Failed: Theater calendar sync")


if __name__ == "__main__":
    unittest.main()

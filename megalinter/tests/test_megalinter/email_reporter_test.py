#!/usr/bin/env python3
import email
import tempfile
import unittest
import uuid
from email.header import decode_header, make_header
from email.utils import parseaddr
from unittest import mock

from megalinter import config
from megalinter.reporters.EmailReporter import EmailReporter


class FakeMaster:
    def __init__(self, request_id):
        self.request_id = request_id
        self.status = "error"
        self.has_updated_sources = 0


class EmailReporterTest(unittest.TestCase):
    def setUp(self):
        self.request_id = str(uuid.uuid1())
        config.init_config(self.request_id)
        config.set_value(self.request_id, "EMAIL_REPORTER_EMAIL", "team@example.com")
        config.set_value(self.request_id, "EMAIL_REPORTER_SMTP_PASSWORD", "pwd")

    def tearDown(self):
        config.delete(self.request_id)

    def send(self, sender):
        config.set_value(self.request_id, "EMAIL_REPORTER_SENDER", sender)
        with (
            tempfile.TemporaryDirectory() as report_folder,
            mock.patch("smtplib.SMTP_SSL") as smtp,
        ):
            EmailReporter(
                {
                    "master": FakeMaster(self.request_id),
                    "report_folder": report_folder,
                }
            ).produce_report()
        return smtp.return_value.sendmail

    def sent_from(self, sender):
        envelope_sender, recipients, message = self.send(sender).call_args.args
        self.assertEqual(["team@example.com"], recipients)
        return envelope_sender, email.message_from_string(message)["From"]

    def test_message_comes_from_the_configured_sender(self):
        self.assertEqual(
            ("lint@example.com", "lint@example.com"), self.sent_from("lint@example.com")
        )

    def test_only_the_name_of_the_sender_is_encoded(self):
        _, header = self.sent_from("Équipe Lint <lint@example.com>")
        name, address = parseaddr(header)
        self.assertEqual("lint@example.com", address)
        self.assertEqual("Équipe Lint", str(make_header(decode_header(name))))

    def test_empty_sender_falls_back_to_the_default(self):
        self.assertEqual(
            ("megalinter@gmail.com", "megalinter@gmail.com"), self.sent_from("")
        )

    def test_invalid_sender_does_not_stop_the_run(self):
        with self.assertLogs(level="WARNING") as logs:
            sendmail = self.send("Lint <équipe@example.com>")
        sendmail.assert_not_called()
        self.assertIn("Unable to send e-mail", logs.output[0])

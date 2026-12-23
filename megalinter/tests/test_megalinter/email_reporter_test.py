#!/usr/bin/env python3
import email
import tempfile
import unittest
import uuid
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

    def test_message_comes_from_the_configured_sender(self):
        config.set_value(self.request_id, "EMAIL_REPORTER_SENDER", "lint@example.com")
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
        sender, recipients, message = smtp.return_value.sendmail.call_args.args
        self.assertEqual("lint@example.com", sender)
        self.assertEqual(["team@example.com"], recipients)
        self.assertEqual("lint@example.com", email.message_from_string(message)["From"])

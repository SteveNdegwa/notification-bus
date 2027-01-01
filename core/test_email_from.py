"""Every outgoing email shows the platform display name with the provider's own address."""
from email import message_from_string
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from core.backend.providers.base_provider import branded_from
from core.backend.providers.djmail import DJMailProvider
from core.backend.providers.gmail_smtp_server import GmailSMTPServer
from core.backend.providers.mailgun import MailgunProvider
from core.models import Notification

CONTENT = {"subject": "Hello", "message": "Hi"}


class BrandedFromTests(SimpleTestCase):
    def test_default_name_replaces_configured_name(self):
        self.assertEqual(branded_from("RentWave Market Read <mvpmtech@gmail.com>"),
                         "Tanzira Notifications <mvpmtech@gmail.com>")
        self.assertEqual(branded_from("sender@mg.example.com"), "Tanzira Notifications <sender@mg.example.com>")

    @override_settings(EMAIL_FROM_NAME="Ops Desk")
    def test_setting_overrides_name(self):
        self.assertEqual(branded_from("QuickBills <a@example.org>"), "Ops Desk <a@example.org>")

    def test_empty_address_unchanged(self):
        self.assertEqual(branded_from(""), "")
        self.assertEqual(branded_from(None), "")


class GmailFromTests(SimpleTestCase):
    def send(self, from_address):
        config = {"host": "smtp.example.org", "port": "587", "sender": "s", "password": "p",
                  "from_address": from_address}
        with patch("core.backend.providers.gmail_smtp_server.smtplib.SMTP") as smtp:
            self.assertEqual(GmailSMTPServer(config).send(["to@example.org"], dict(CONTENT)),
                             Notification.Status.SENT)
        kwargs = smtp.return_value.sendmail.call_args.kwargs
        return message_from_string(kwargs["msg"])["From"], kwargs["from_addr"]

    def test_header_uses_platform_name_and_envelope_is_bare(self):
        header, envelope = self.send("RentWave Market Read <mvpmtech@gmail.com>")
        self.assertEqual(header, "Tanzira Notifications <mvpmtech@gmail.com>")
        self.assertEqual(envelope, "mvpmtech@gmail.com")

    def test_empty_from_address_keeps_previous_behaviour(self):
        header, envelope = self.send("")
        self.assertEqual(header, "")
        self.assertEqual(envelope, "")


class MailgunFromTests(SimpleTestCase):
    @patch("core.backend.providers.mailgun.requests.post")
    def test_from_uses_platform_name(self, post):
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"id": "<id@example.com>"}
        config = {"domain": "mg.example.com", "api_key": "k", "from_address": "QuickBills <billing@mg.example.com>"}
        self.assertEqual(MailgunProvider(config).send(["to@example.org"], dict(CONTENT)), Notification.Status.SENT)
        self.assertEqual(post.call_args.kwargs["data"]["from"], "Tanzira Notifications <billing@mg.example.com>")


class DJMailFromTests(SimpleTestCase):
    @patch("core.backend.providers.djmail.requests.post")
    def test_sender_left_to_djmail(self, post):
        # DJMail's /api/send/ has no sender field; its DEFAULT_FROM_EMAIL carries the display name.
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"results": [{"id": 1, "status": "queued"}]}
        config = {"endpoint": "https://mail.example.org/api/send/", "api_key": "key"}
        self.assertEqual(DJMailProvider(config).send(["to@example.org"], dict(CONTENT)), Notification.Status.SENT)
        payload = post.call_args.kwargs["json"]
        self.assertFalse({"from", "sender"} & payload.keys())

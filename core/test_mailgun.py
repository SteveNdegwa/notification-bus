from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase, override_settings

from core.backend.notification_manager import NotificationManager
from core.models import Notification, Provider, ProviderConfig, ProviderConfigEntry, System, Template


@override_settings(TESTING=True)
class MailgunTests(TestCase):
    def setUp(self):
        call_command("setup_mailgun")
        self.system = System.objects.create(name="RentWave")
        self.provider = Provider.objects.get(slug="mailgun")
        self.assertFalse(self.provider.is_active)
        self.provider.is_active = True
        self.provider.save()
        config = ProviderConfig.objects.create(provider=self.provider, name="EU")
        for key, value in {"region": "eu", "api_key": "test", "domain": "mg.example.com",
                           "from_address": "sender@mg.example.com"}.items():
            ProviderConfigEntry.objects.create(provider_config=config, value=value,
                                                definition=self.provider.config_definitions.get(key=key))
        call_command("setup_mailgun")

    def submit(self, context):
        return self.client.post("/api/core/send-notification/", {
            "notification_type": "email", "template": "welcome", "recipients": ["a@example.com"],
            "context": context}, content_type="application/json", HTTP_X_API_KEY=self.system.api_key)

    @patch("core.backend.providers.mailgun.requests.post")
    def test_origin(self, post):
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"id": "<id@example.com>"}
        response = self.submit({"subject": "Welcome", "message": "{{ literal }}",
                                "html": "<b>Hello</b>", "attachments": [
                                    {"name": "test.pdf", "contentType": "application/pdf", "contentBytes": "cGRm"}]})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(NotificationManager().send_notification(Notification.objects.get()))
        self.assertEqual(post.call_args.args[0], "https://api.eu.mailgun.net/v3/mg.example.com/messages")
        self.assertEqual(post.call_args.kwargs["data"]["text"], "{{ literal }}")
        self.assertEqual(post.call_args.kwargs["data"]["html"], "<b>Hello</b>")
        self.assertEqual(post.call_args.kwargs["files"][0][1][1], b"pdf")

    @patch("core.backend.providers.mailgun.requests.post")
    def test_database_precedence_and_provider_failure(self, post):
        Template.objects.create(system=self.system, notification_type=self.provider.notification_type,
                                code="welcome", name="Welcome", subject="Database", body="Hello {{ name }}")
        self.submit({"name": "Jane", "subject": "Caller", "message": "Ignore", "html": "Ignore"})
        post.return_value.status_code = 401
        self.assertFalse(NotificationManager().send_notification(Notification.objects.get()))
        self.assertEqual(post.call_args.kwargs["data"]["text"], "Hello Jane")
        self.assertNotIn("html", post.call_args.kwargs["data"])

    def test_missing_content(self):
        self.assertEqual(self.submit({}).status_code, 400)
        self.assertFalse(Notification.objects.exists())

    def test_origin_is_scoped_and_only_inline_attachments_allowed(self):
        Template.objects.create(system=System.objects.create(name="Other"), notification_type=self.provider.notification_type,
                                code="welcome", name="Other", body="Other system")
        context = {"origin_email": {"subject": "Code", "html": "<b>123</b>"}}
        self.assertEqual(self.submit({**context, "attachments": ["local.txt"]}).status_code, 400)
        self.assertEqual(self.submit(context).status_code, 200)
        self.assertIsNone(Notification.objects.get().template)

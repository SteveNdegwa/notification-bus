from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase

from core.backend.providers.djmail import DJMailProvider
from core.models import Notification, Provider


class DJMailTests(TestCase):
    def test_registration(self):
        call_command("setup_djmail")
        call_command("setup_djmail")
        provider = Provider.objects.get(slug="djmail")
        self.assertFalse(provider.is_active)
        self.assertEqual(provider.config_definitions.count(), 2)

    @patch("core.backend.providers.djmail.requests.post")
    def test_delivery(self, post):
        config = {"endpoint": "https://mail.example.org/api/send/", "api_key": "key"}
        client = DJMailProvider(config)
        body = {"message": "<b>Hello</b>", "is_html": True, "subject": "Hello"}
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"results": [{"id": 25, "status": "queued"}]}
        self.assertEqual(client.send(["to@example.org"], body), Notification.Status.SENT)
        self.assertEqual(post.call_args.kwargs["json"]["html"], body["message"])
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer key")
        post.return_value.json.return_value = {"sandbox": True, "results": [{"status": "captured"}]}
        self.assertEqual(client.send(["to@example.org"], body), Notification.Status.FAILED)
        config["endpoint"] = "http://mail.example.org/api/send/"
        self.assertFalse(client.validate_config())

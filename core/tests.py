import json
import tempfile
from unittest import mock

from celery import Task
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from core.models import Notification, NotificationType, System, Template
from core.tasks import process_existing_notification


class SynchronousWhenTestingTests(TestCase):
    def setUp(self):
        self.system = System.objects.create(name="Hifadhi")
        self.sms = NotificationType.objects.create(name="sms")
        self.notification = Notification.objects.create(
            system=self.system, notification_type=self.sms, recipients=["254700000001"], context={})

    @override_settings(TESTING=True)
    def test_delay_runs_inline_without_a_broker(self):
        with mock.patch("core.tasks.NotificationManager.send_notification", return_value=True) as send, \
                mock.patch.object(Task, "apply_async") as broker:
            result = process_existing_notification.delay(str(self.notification.id))
        send.assert_called_once()
        broker.assert_not_called()
        self.assertEqual(result.get(), "success")

    @override_settings(TESTING=True)
    def test_a_failing_task_does_not_loop_or_raise(self):
        with mock.patch("core.tasks.NotificationManager.send_notification", side_effect=RuntimeError("down")) as send:
            result = process_existing_notification.delay(str(self.notification.id))
        self.assertEqual(send.call_count, 1)  # no eager retry storm
        self.assertFalse(result.successful())

    @override_settings(TESTING=False)
    def test_queues_to_celery_otherwise(self):
        with mock.patch.object(Task, "apply_async", return_value="queued") as broker:
            self.assertEqual(process_existing_notification.delay("abc"), "queued")
        broker.assert_called_once()

    def test_send_notification_api_delivers_in_the_request_when_testing(self):
        Template.objects.create(name="OTP", code="hifadhi_otp_sms", system=self.system, notification_type=self.sms,
                                body="{{ otp }} is your code")
        with override_settings(TESTING=True), \
                mock.patch("core.tasks.NotificationManager.send_notification", return_value=True) as send, \
                self.captureOnCommitCallbacks(execute=True):
            response = self.client.post("/api/core/send-notification/", data=json.dumps({
                "notification_type": "sms", "recipients": ["+254700000002"], "template": "hifadhi_otp_sms",
                "context": {"otp": "123456"}}), content_type="application/json", HTTP_X_API_KEY=self.system.api_key)
        self.assertEqual(response.status_code, 200, response.content)
        send.assert_called_once()
        self.assertEqual(send.call_args.args[0].recipients, ["254700000002"])


class ImportTemplatesTests(TestCase):
    def write(self, data):
        fh = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump(data, fh)
        fh.close()
        return fh.name

    def test_creates_then_updates_templates_for_a_system(self):
        system = System.objects.create(name="Hifadhi")
        path = self.write({"system": "Hifadhi", "templates": [
            {"code": "hifadhi_otp_email", "name": "OTP (email)", "notification_type": "email",
             "subject": "Code {{ otp }}", "body": "<p>{{ otp }}</p>"},
            {"code": "hifadhi_otp_sms", "name": "OTP (SMS)", "notification_type": "sms", "body": "{{ otp }}"}]})
        call_command("import_templates", path)
        self.assertEqual(Template.objects.filter(system=system).count(), 2)
        self.assertEqual(NotificationType.objects.filter(name__in=["email", "sms"]).count(), 2)

        path = self.write({"templates": [{"code": "HIFADHI_OTP_SMS", "name": "OTP (SMS)", "notification_type": "sms",
                                          "body": "Code: {{ otp }}"}]})
        call_command("import_templates", path, system="Hifadhi")
        self.assertEqual(Template.objects.filter(system=system).count(), 2)
        self.assertEqual(Template.objects.get(code="hifadhi_otp_sms").body, "Code: {{ otp }}")

    def test_rejects_unknown_system_and_bad_templates(self):
        with self.assertRaises(CommandError):
            call_command("import_templates", self.write({"system": "Nope", "templates": [
                {"code": "x", "notification_type": "sms", "body": "b"}]}))
        System.objects.create(name="Hifadhi")
        with self.assertRaises(CommandError):
            call_command("import_templates", self.write({"system": "Hifadhi", "templates": [
                {"code": "x", "notification_type": "email", "body": "no subject"}]}))

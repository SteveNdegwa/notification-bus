import io
import json
import tempfile
import threading
import time
from unittest import mock

from celery import Task
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, TransactionTestCase, override_settings

from core.models import (
    Notification, NotificationType, Provider, ProviderConfig, ProviderConfigEntry, System, Template,
)
from core.tasks import process_existing_notification
from notify.celery import app

_attempts: list = []


@app.task(bind=True, name="tests.flaky", max_retries=2)
def flaky(self, fail_times: int):
    _attempts.append(self.request.retries)
    if len(_attempts) <= fail_times:
        raise self.retry(exc=RuntimeError("provider down"), countdown=0)
    return "ok"


def _wait_for(predicate, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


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


@override_settings(TESTING=True, RUNNING_TESTS=False)
class ThreadedWhenTestingTests(TransactionTestCase):
    """Local runs (TESTING outside ``manage.py test``): tasks run in background threads."""

    def setUp(self):
        _attempts.clear()

    def test_retries_run_in_new_threads_until_success(self):
        with mock.patch.object(Task, "apply_async", wraps=None) as broker:
            broker.side_effect = AssertionError("broker used")
            flaky.delay(2)
            self.assertTrue(_wait_for(lambda: len(_attempts) == 3))
        self.assertEqual(_attempts, [0, 1, 2])  # request.retries counted like a worker

    def test_stops_after_max_retries(self):
        flaky.delay(99)
        self.assertTrue(_wait_for(lambda: len(_attempts) == 3))
        time.sleep(0.3)
        self.assertEqual(len(_attempts), 3)  # first run + max_retries=2, then given up

    def test_send_notification_api_answers_before_delivery(self):
        system = System.objects.create(name="Hifadhi")
        sms = NotificationType.objects.create(name="sms")
        Template.objects.create(name="OTP", code="hifadhi_otp_sms", system=system, notification_type=sms,
                                body="{{ otp }} is your code")
        release, delivered = threading.Event(), threading.Event()

        def slow_provider(notification):
            release.wait(5)
            delivered.set()
            return True

        with mock.patch("core.tasks.NotificationManager.send_notification", side_effect=slow_provider):
            response = self.client.post("/api/core/send-notification/", data=json.dumps({
                "notification_type": "sms", "recipients": ["+254700000002"], "template": "hifadhi_otp_sms",
                "context": {"otp": "123456"}}), content_type="application/json", HTTP_X_API_KEY=system.api_key)
            self.assertEqual(response.status_code, 200, response.content)
            self.assertFalse(delivered.is_set())  # the request did not wait for the provider
            release.set()
            self.assertTrue(delivered.wait(5))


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


class LoadInitialDataTests(TestCase):
    def load(self):
        call_command("load_initial_data", stdout=io.StringIO())

    def test_loads_everything_once_into_an_empty_database(self):
        self.load()
        counts = [m.objects.count() for m in (System, Provider, ProviderConfig, ProviderConfigEntry, Template)]
        self.assertTrue(all(counts))
        self.load()
        self.assertEqual(
            counts, [m.objects.count() for m in (System, Provider, ProviderConfig, ProviderConfigEntry, Template)])

    def test_adds_missing_records_and_keeps_existing_ones(self):
        # Same names as the fixture, but created here, so with different IDs.
        email = NotificationType.objects.create(name="email", description="mine")
        system = System.objects.create(name="Hifadhi", api_key="live-key")
        Template.objects.create(name="Edited", code="hifadhi_otp_email", system=system, notification_type=email,
                                subject="Edited", body="Edited")
        self.load()
        email.refresh_from_db()
        system.refresh_from_db()
        self.assertEqual((email.description, system.api_key), ("mine", "live-key"))
        self.assertEqual(Template.objects.get(code="hifadhi_otp_email").body, "Edited")
        self.assertEqual(System.objects.count(), 1)
        self.assertGreater(Template.objects.filter(system=system).count(), 1)
        self.assertEqual(Provider.objects.get(slug="gmail-smtp-server").notification_type, email)

    def test_restores_only_the_missing_record(self):
        self.load()
        total = Template.objects.count()
        Template.objects.filter(code="hifadhi_otp_sms").delete()
        self.load()
        self.assertEqual(Template.objects.count(), total)

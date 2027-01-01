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

from core.backend.notification_types.email_notification import EmailNotification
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


class EmailBrandingTests(TestCase):
    LOGO = "https://cdn.example.org/rentwave.png"

    def setUp(self):
        self.system = System.objects.create(name="RentWave")
        self.email = NotificationType.objects.create(name="email")

    def content(self, **context):
        notification = Notification.objects.create(
            system=self.system, notification_type=self.email, recipients=["to@example.org"],
            context={"subject": "Hello", **context})
        return EmailNotification(notification).prepare_content()

    def test_context_brand_wraps_plain_text_with_the_logo(self):
        content = self.content(message="Hi <Ari>\nLine two", brand={
            "name": "RentWave", "logo_url": self.LOGO, "color": "#123abc", "url": "https://rentwave.example"})
        self.assertTrue(content["is_html"])
        self.assertIn(f'<img src="{self.LOGO}" alt="RentWave"', content["message"])
        self.assertIn('<a href="https://rentwave.example"', content["message"])
        self.assertIn("background-color:#123abc", content["message"])
        self.assertIn("Hi &lt;Ari&gt;<br>Line two", content["message"])
        self.assertEqual(content["text"], "Hi <Ari>\nLine two")

    def test_html_fragment_is_wrapped_with_a_text_alternative(self):
        content = self.content(html="<p>Rent &amp; fees due</p>", brand={"name": "RentWave", "logo_url": self.LOGO})
        self.assertTrue(content["message"].startswith("<!DOCTYPE html>"))
        self.assertIn("<p>Rent &amp; fees due</p>", content["message"])
        self.assertIn(self.LOGO, content["message"])
        self.assertIn("background-color:#0284c7", content["message"])
        self.assertEqual(content["text"], "Rent & fees due")

    def test_template_fragment_is_wrapped(self):
        template = Template.objects.create(name="Welcome", code="welcome", system=self.system,
                                           notification_type=self.email, subject="Hi", body="<p>{{ name }}</p>")
        notification = Notification.objects.create(
            system=self.system, notification_type=self.email, recipients=["to@example.org"], template=template,
            context={"name": "Ari", "brand": {"name": "RentWave", "logo_url": self.LOGO}})
        content = EmailNotification(notification).prepare_content()
        self.assertIn(self.LOGO, content["message"])
        self.assertIn("<p>Ari</p>", content["message"])
        self.assertEqual(content["text"], "Ari")

    def test_logo_is_injected_after_the_body_tag_of_a_full_document(self):
        html = '<html><body style="margin:0"><p>Hello</p></body></html>'
        content = self.content(html=html, brand={"name": "RentWave", "logo_url": self.LOGO})
        head, rest = content["message"].split('<body style="margin:0">')
        self.assertEqual(head, "<html>")
        self.assertTrue(rest.startswith("<table"))
        self.assertIn(self.LOGO, rest.split("<p>Hello</p>")[0])

    def test_full_document_already_showing_the_logo_is_untouched(self):
        html = f'<html><body><img src="{self.LOGO}"><p>Hello</p></body></html>'
        content = self.content(html=html, brand={"name": "RentWave", "logo_url": self.LOGO})
        self.assertEqual(content["message"], html)

    def test_falls_back_to_the_system_logo(self):
        self.system.email_logo_url = "https://cdn.example.org/system.png"
        self.system.email_brand_color = "#0f766e"
        self.system.save()
        content = self.content(message="Hello")
        self.assertIn('<img src="https://cdn.example.org/system.png" alt="RentWave"', content["message"])
        self.assertIn("background-color:#0f766e", content["message"])

    def test_invalid_brand_is_ignored(self):
        for brand in ("https://cdn.example.org/x.png", {"name": "X", "logo_url": "javascript:alert(1)"},
                      {"name": 5, "logo_url": self.LOGO}, {"name": "X"}):
            content = self.content(message="Hello", brand=brand)
            self.assertEqual((content["message"], content["is_html"]), ("Hello", False), brand)
        content = self.content(message="Hello", brand={"name": '"><script>', "logo_url": self.LOGO, "color": "red"})
        self.assertNotIn("<script>", content["message"])
        self.assertIn('alt="&quot;&gt;&lt;script&gt;"', content["message"])
        self.assertIn("background-color:#0284c7", content["message"])

    def test_brand_values_are_not_rendered_as_template_code(self):
        content = self.content(message="Hello", brand={"name": "{{ subject }}", "logo_url": self.LOGO})
        self.assertIn('alt="{{ subject }}"', content["message"])

    def test_unbranded_email_is_unchanged(self):
        content = self.content(message="Hello", html="<p>Hello</p>")
        self.assertEqual((content["message"], content["text"]), ("<p>Hello</p>", "Hello"))
        self.assertEqual(self.content(message="Hello")["message"], "Hello")

    def test_known_logo_width_replaces_the_height(self):
        for width in (180, "180"):
            message = self.content(message="Hello", brand={"name": "RentWave", "logo_url": self.LOGO,
                                                           "width": width})["message"]
            self.assertIn('width="180" style="display:block;width:180px;height:auto;', message)
            self.assertNotIn('height="36"', message)
        for width in (0, 601, -5, "12px", "", True, 1.5, None):
            message = self.content(message="Hello", brand={"name": "RentWave", "logo_url": self.LOGO,
                                                           "width": width})["message"]
            self.assertIn(self.LOGO, message, width)  # the brand itself stays valid
            self.assertIn('height="36"', message, width)
            self.assertNotIn('width="', message.split("<img")[1].split(">")[0], width)

    def test_system_logo_width(self):
        self.system.email_logo_url = "https://cdn.example.org/system.png"
        self.system.email_logo_width = 240
        self.system.save()
        self.assertIn('width="240"', self.content(message="Hello")["message"])

    def test_gmail_sends_the_text_alternative(self):
        from core.backend.providers.gmail_smtp_server import GmailSMTPServer
        content = self.content(message="Hello", brand={"name": "RentWave", "logo_url": self.LOGO})
        provider = GmailSMTPServer({"host": "smtp.example.org", "port": "587", "sender": "s", "password": "p"})
        with mock.patch("core.backend.providers.gmail_smtp_server.smtplib.SMTP") as smtp:
            self.assertEqual(provider.send(["to@example.org"], content), Notification.Status.SENT)
        sent = smtp.return_value.sendmail.call_args.kwargs["msg"]
        self.assertIn("multipart/alternative", sent)
        self.assertIn("text/plain", sent)
        self.assertIn("text/html", sent)

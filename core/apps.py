from django.apps import AppConfig
from django.conf import settings
from django.core import checks


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'core'

    def ready(self):
        checks.register(check_task_mode)


def check_task_mode(app_configs=None, **kwargs):
    """Without TESTING, notifications are queued to Celery; with no broker configured, every send
    would answer 503 ("queue unavailable"). Say so at startup instead of at the first send."""
    if getattr(settings, "TESTING", False) or settings.CELERY_BROKER_URL:
        return []
    return [checks.Warning(
        "TESTING is off and CELERY_BROKER_URL is empty, so notifications cannot be queued.",
        hint="For local runs put TESTING=True in .env (next to manage.py) to send from background threads; "
             "otherwise set CELERY_BROKER_URL and run a Celery worker.",
        id="core.W001")]

import logging
import os

from celery import Celery, Task

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'notify.settings')

logger = logging.getLogger(__name__)


class _SyncResult:
    """Returned instead of an AsyncResult when a task ran synchronously."""

    def __init__(self, value=None, error=None):
        self.result, self.error = value, error

    def successful(self):
        return self.error is None

    def get(self, *args, **kwargs):
        if self.error is not None:
            raise self.error
        return self.result


class NotifyTask(Task):
    """With the TESTING environment variable set, ``delay``/``apply_async`` run the task right here,
    synchronously and once, instead of queueing it: no broker or worker is needed. Retries and
    countdowns do not apply (a failing task is logged and its error kept on the result)."""

    def apply_async(self, args=None, kwargs=None, **options):
        from django.conf import settings

        if not getattr(settings, "TESTING", False):
            return super().apply_async(args=args, kwargs=kwargs, **options)
        try:
            # A direct call runs the task body in-process; ``self.retry`` then re-raises the error.
            return _SyncResult(self(*(args or ()), **(kwargs or {})))
        except Exception as ex:  # noqa: BLE001 - keep the caller (e.g. an API request) alive
            logger.exception("Task %s failed (TESTING: ran synchronously)", self.name)
            return _SyncResult(error=ex)


app = Celery("notify", task_cls=NotifyTask)
app.config_from_object('django.conf:settings', namespace='CELERY')
app.conf.task_default_queue = "notification_queue"
app.autodiscover_tasks()

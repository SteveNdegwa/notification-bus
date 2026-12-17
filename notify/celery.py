import logging
import os
import threading
import time
import uuid

from celery import Celery, Task
from celery.exceptions import Retry

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'notify.settings')

logger = logging.getLogger(__name__)

# Longest wait honoured for a countdown/eta in TESTING (thread) mode.
MAX_THREAD_DELAY_SECONDS = 300


class _LocalResult:
    """Returned instead of an AsyncResult when a task runs in this process (TESTING)."""

    def __init__(self, task_id, value=None, error=None):
        self.id, self.result, self.error = task_id, value, error

    def successful(self):
        return self.error is None

    def get(self, *args, **kwargs):
        if self.error is not None:
            raise self.error
        return self.result


class NotifyTask(Task):
    """With the TESTING environment variable set, ``delay``/``apply_async`` never touch a broker:

    * the task runs in a background thread, started once the current transaction commits, so the
      API answers at once while the provider (SMTP, SMS gateway...) is contacted in the background;
    * ``self.retry(countdown=...)`` works as under a worker: the retry runs in a new thread after
      the countdown, with ``request.retries`` counted, until ``max_retries``;
    * under ``manage.py test`` (RUNNING_TESTS) the task runs inline instead, so tests stay
      deterministic; errors are logged and kept on the result, never raised to the caller.
    """

    def apply_async(self, args=None, kwargs=None, **options):
        from django.conf import settings

        if not getattr(settings, "TESTING", False):
            return super().apply_async(args=args, kwargs=kwargs, **options)
        args, kwargs = tuple(args or ()), dict(kwargs or {})
        task_id = options.get("task_id") or str(uuid.uuid4())
        if getattr(settings, "RUNNING_TESTS", False):
            try:
                # A direct call runs the task body in-process; ``self.retry`` then re-raises the error.
                return _LocalResult(task_id, self(*args, **kwargs))
            except Exception as ex:  # noqa: BLE001 - keep the caller (e.g. an API request) alive
                logger.exception("Task %s failed (TESTING: ran inline)", self.name)
                return _LocalResult(task_id, error=ex)

        from django.db import transaction

        def start():
            threading.Thread(target=self._run_in_thread, args=(task_id, args, kwargs, options),
                             name=f"{self.name}[{task_id[:8]}]", daemon=True).start()

        transaction.on_commit(start)  # runs at once when no transaction is open
        return _LocalResult(task_id)

    def _run_in_thread(self, task_id, args, kwargs, options):
        from django.db import connections
        from django.utils import timezone

        delay = options.get("countdown") or 0
        eta = options.get("eta")
        if eta is not None and not isinstance(eta, str):
            delay = (eta - timezone.now()).total_seconds()
        if delay and delay > 0:
            time.sleep(min(delay, MAX_THREAD_DELAY_SECONDS))
        retries = int(options.get("retries") or 0)
        # A worker-like request: ``self.retry`` then schedules the next attempt through apply_async
        # (another thread) instead of re-raising, and ``self.request.retries`` counts attempts.
        self.push_request(id=task_id, args=list(args), kwargs=kwargs, retries=retries, is_eager=False,
                          called_directly=False, delivery_info={}, hostname="testing-thread")
        try:
            self.run(*args, **kwargs)
        except Retry as ex:
            logger.info("Task %s[%s] retry %s scheduled in %ss", self.name, task_id, retries + 1, ex.when)
        except Exception:  # noqa: BLE001 - nothing above a thread to report to
            logger.exception("Task %s[%s] failed (TESTING: ran in a thread)", self.name, task_id)
        finally:
            self.pop_request()
            connections.close_all()  # this thread's connections only


app = Celery("notify", task_cls=NotifyTask)
app.config_from_object('django.conf:settings', namespace='CELERY')
app.conf.task_default_queue = "notification_queue"
app.autodiscover_tasks()

"""Load core/fixtures/initial_data.json into a fresh database.

    python manage.py load_initial_data

Runs at container start, after ``migrate``. It does nothing once any of the fixture's tables has
rows, so later admin edits are never overwritten. To load the fixture regardless, resetting the
records it contains, run ``python manage.py loaddata initial_data``.
"""
from django.core.management import call_command
from django.core.management.base import BaseCommand

from core.models import NotificationType, Provider, System, Template


class Command(BaseCommand):
    help = "Load the initial_data fixture if the database has no notification setup yet."

    def handle(self, *args, **options):
        for model in (NotificationType, System, Provider, Template):
            if model.objects.exists():
                self.stdout.write(f"Initial data skipped: {model._meta.verbose_name} records already exist.")
                return
        call_command("loaddata", "initial_data", app_label="core", stdout=self.stdout)

"""Add records from core/fixtures/initial_data.json that the database does not have yet.

    python manage.py load_initial_data [--dry-run]

Runs at every container start, after ``migrate``. Records that already exist are left exactly as
they are, so admin edits are kept; only missing ones are inserted. A record counts as existing when
its ID or its unique name/slug/code matches, and new records are linked to the existing ones even if
their IDs differ from the fixture's. A fixture record deleted in the admin is added again on the
next start: deactivate it, or remove it from the fixture, instead.

To overwrite existing records with the fixture, run ``python manage.py loaddata initial_data``.
"""
from collections import Counter
from pathlib import Path

from django.core import serializers
from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import (
    NotificationType, Provider, ProviderConfig, ProviderConfigDefinition, ProviderConfigEntry, System, Template,
)

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "initial_data.json"

# Field sets that identify a record besides its ID (they mirror the models' unique constraints).
UNIQUE_KEYS = {
    NotificationType: [("name",)],
    System: [("name",)],
    Provider: [("slug",), ("name",)],
    ProviderConfigDefinition: [("provider_id", "key"), ("provider_id", "name")],
    ProviderConfig: [("provider_id", "name")],
    ProviderConfigEntry: [("provider_config_id", "definition_id")],
    Template: [("system_id", "organization_remote_code", "code")],
}


class Command(BaseCommand):
    help = "Insert records from the initial_data fixture that do not exist yet; never changes existing ones."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Report what would be added without saving")

    def handle(self, *args, dry_run=False, **options):
        self.ids = {}  # (model, fixture id) -> id in this database
        added, existing = [], Counter()
        with transaction.atomic(), FIXTURE.open(encoding="utf-8") as fh:
            for item in serializers.deserialize("json", fh):
                obj, model = item.object, type(item.object)
                fixture_id = obj.pk
                self.relink(item)
                match = self.find_existing(obj)
                if match is None:
                    item.save()
                    added.append(f"{model._meta.verbose_name}: {obj}")
                else:
                    existing[model] += 1
                self.ids[model, fixture_id] = obj.pk if match is None else match
            if dry_run:
                transaction.set_rollback(True)
        for line in added:
            self.stdout.write(f"  + {line}")
        verb = "would add" if dry_run else "added"
        self.stdout.write(f"Initial data: {verb} {len(added)}, kept {sum(existing.values())} existing.")

    def relink(self, item):
        """Point the record's relations at the matching rows of this database."""
        for field in item.object._meta.concrete_fields:
            if field.is_relation:
                value = getattr(item.object, field.attname)
                setattr(item.object, field.attname, self.ids.get((field.related_model, value), value))
        for name, values in (item.m2m_data or {}).items():
            related = item.object._meta.get_field(name).related_model
            item.m2m_data[name] = [
                self.ids.get((related, pk), pk) for pk in (getattr(value, "pk", value) for value in values)
            ]

    @staticmethod
    def find_existing(obj):
        model = type(obj)
        for fields in [("pk",), *UNIQUE_KEYS.get(model, [])]:
            match = model.objects.filter(**{
                (f"{name}__isnull" if getattr(obj, name) is None else name):
                    (True if getattr(obj, name) is None else getattr(obj, name))
                for name in fields
            }).values_list("pk", flat=True).first()
            if match is not None:
                return match
        if model is System and obj.is_internal:  # only one internal system is allowed
            return System.objects.filter(is_internal=True).values_list("pk", flat=True).first()
        return None

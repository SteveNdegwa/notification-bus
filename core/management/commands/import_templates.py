"""Load notification templates from a JSON file (e.g. one exported by a client system).

    python manage.py import_templates hifadhi_templates.json --system "Hifadhi"

File format::

    {"system": "Hifadhi",                       # optional default for --system
     "templates": [{"code": "hifadhi_otp_sms", "name": "...", "notification_type": "sms",
                    "subject": "", "body": "{{ otp }} is your code", "description": "..."}]}

Templates are matched on (system, code) and updated in place, so re-running the command after
editing the file is safe. Without a system the templates are global (usable by every system).
"""
import json

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import NotificationType, System, Template


class Command(BaseCommand):
    help = "Create or update notification templates from a JSON file."

    def add_arguments(self, parser):
        parser.add_argument("path", help="JSON file with a 'templates' list")
        parser.add_argument("--system", help="System name the templates belong to (default: the file's 'system')")
        parser.add_argument("--global", dest="global_", action="store_true",
                            help="Import as global templates (no system)")
        parser.add_argument("--dry-run", action="store_true", help="Validate and report without saving")

    def handle(self, path, system=None, global_=False, dry_run=False, **options):
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError) as ex:
            raise CommandError(f"Cannot read {path}: {ex}")
        items = data.get("templates") if isinstance(data, dict) else None
        if not isinstance(items, list) or not items:
            raise CommandError("The file must contain a non-empty 'templates' list")

        target = None
        if not global_:
            name = system or data.get("system")
            if not name:
                raise CommandError("Pass --system NAME (or --global)")
            target = System.objects.filter(name=name).first()
            if target is None:
                raise CommandError(f"System '{name}' does not exist. Create it in the admin first.")

        created = updated = 0
        with transaction.atomic():
            for item in items:
                code = str(item.get("code") or "").strip().lower()
                kind = str(item.get("notification_type") or "").strip().lower()
                if not code or not kind or not item.get("body"):
                    raise CommandError(f"Each template needs code, notification_type and body: {item!r}")
                if kind == "email" and not item.get("subject"):
                    raise CommandError(f"Email template '{code}' needs a subject")
                notification_type, _ = NotificationType.objects.get_or_create(name=kind)
                template = Template.objects.filter(system=target, organization_remote_code="", code=code).first()
                fields = {"name": str(item.get("name") or code)[:100], "notification_type": notification_type,
                          "subject": item.get("subject", "")[:255], "body": item["body"],
                          "description": (item.get("description") or "")[:100] or None, "is_active": True}
                if template is None:
                    template = Template(system=target, organization_remote_code="", code=code, **fields)
                    created += 1
                else:
                    for key, value in fields.items():
                        setattr(template, key, value)
                    updated += 1
                template.save()  # Template.save() runs full_clean()
            if dry_run:
                transaction.set_rollback(True)
        scope = f"system '{target.name}'" if target else "global scope"
        verb = "Would import" if dry_run else "Imported"
        self.stdout.write(self.style.SUCCESS(f"{verb} {created + updated} templates for {scope} "
                                             f"({created} new, {updated} updated)."))

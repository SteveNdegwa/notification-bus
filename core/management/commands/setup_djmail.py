from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import NotificationType, Provider, ProviderConfigDefinition


class Command(BaseCommand):
    help = "Register DJMail and its database settings without enabling delivery or replacing credentials."

    @transaction.atomic
    def handle(self, **options):
        email, _ = NotificationType.objects.get_or_create(name="email")
        provider, _ = Provider.objects.get_or_create(
            slug="djmail", defaults={"name": "DJMail", "class_name": "DJMailProvider",
                                      "notification_type": email, "priority": 100, "is_active": False})
        if provider.class_name != "DJMailProvider" or provider.notification_type != email:
            raise CommandError("Existing djmail slug belongs to another provider.")
        for key in ("endpoint", "api_key"):
            ProviderConfigDefinition.objects.get_or_create(
                provider=provider, key=key, defaults={"name": key.replace("_", " ").title()})
        self.stdout.write("DJMail registered. Configure its account and enable the provider in admin.")

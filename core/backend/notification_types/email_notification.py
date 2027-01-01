import re
from typing import Dict

from django.core.exceptions import ValidationError
from django.template import Template, Context

from core.backend.email_attachments import get_email_attachments
from core.backend.email_branding import apply_brand, resolve_brand
from core.backend.notification_types.base_notification import BaseNotification


class EmailNotification(BaseNotification):
    """
    Handles the preparation and validation of email notifications.
    Inherits from BaseNotification and implements email-specific logic.
    """

    def prepare_content(self) -> Dict:
        """
        Renders the subject and body using Django's Template system and the provided context.
        Assembles a dictionary of email content including optional fields.

        :return: A dictionary with rendered email content and metadata.
        """
        if self.template:
            subject = Template(self.template.subject or "").render(Context(self.context))
            message = Template(self.template.body).render(Context(self.context))
            extra = {"is_html": bool(re.search(r"<[^>]+>", message))}
        else:
            # Origin content is already rendered. Never evaluate request data as Django code.
            subject, text, html = self.origin_content()
            message = html or text
            extra = {"is_html": bool(html), "text": text}
        extra = apply_brand({**extra, "message": message}, resolve_brand(self.context, self.notification.system))
        message = extra.pop("message")
        if self.notification.email_thread_id:
            subject = self.notification.email_thread.name

        return {
            **extra,
            "reply_to": self.context.get("reply_to"),
            "headers": self.context.get("headers") or {},
            'cc': self.context.get('cc', None),
            'bcc': self.context.get('bcc', None),
            'attachments': get_email_attachments(self.context),
            'subject': subject,
            'message': message
        }

    def origin_content(self):
        origin = self.context.get("origin_email", self.context)
        if not isinstance(origin, dict):
            raise ValidationError("Invalid origin_email")
        values = [origin.get(k) or "" for k in ("subject", "message", "html")]
        if not all(isinstance(v, str) for v in values):
            raise ValidationError("Origin email fields must be strings")
        subject, text, html = values
        if not (text.strip() or html.strip()):
            raise ValidationError("Missing email message or HTML")
        if (not self.notification.email_thread_id and not subject.strip()) or re.search(r"[\r\n]", subject):
            raise ValidationError("A single-line email subject is required")
        return subject, text, html

    def validate(self) -> bool:
        """
        Validates the recipient email format and ensures subject is present in the template.

        :raises ValidationError: if recipient email is invalid or subject is missing.
        :return: True if validation passes.
        """
        email_pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'

        for recipient in self.recipients:
            if not re.match(email_pattern, recipient):
                raise ValidationError("Invalid email address")

        if not self.template:
            self.origin_content()
        elif not self.notification.email_thread_id and not self.template.subject:
            raise ValidationError("Email template requires a subject")

        return True

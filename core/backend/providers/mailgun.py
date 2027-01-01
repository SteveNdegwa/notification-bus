"""Mailgun HTTP transport. Credentials and region belong to the selected ProviderConfig."""
import base64
import re

import requests

from core.backend.providers.base_provider import BaseProvider, branded_from
from core.models import Notification


class MailgunProvider(BaseProvider):
    supports_email_threads = True
    hosts = {"us": "api.mailgun.net", "eu": "api.eu.mailgun.net"}

    def validate_config(self):
        if (not all(str(self.config.get(k) or "").strip() for k in ("domain", "api_key", "from_address"))
                or not re.fullmatch(r"[a-zA-Z0-9.-]+", self.config["domain"])
                or self.config.get("region", "us") not in self.hosts):
            self.set_last_exception("Mailgun requires domain, api_key, from_address and region us or eu")
            return False
        return True

    def send(self, recipients, content):
        if not self.validate_config():
            return Notification.Status.FAILED
        host = self.hosts[self.config.get("region", "us")]
        url = f"https://{host}/v3/{self.config['domain']}/messages"
        data = {"from": branded_from(self.config["from_address"]), "to": recipients, "subject": content["subject"]}
        data["html" if content.get("is_html") else "text"] = content["message"]
        if content.get("text"):
            data["text"] = content["text"]
        for key in ("cc", "bcc"):
            if content.get(key):
                data[key] = content[key]
        reply = content.get("reply_to") or self.config.get("reply_to")
        if reply:
            data["h:Reply-To"] = reply
        for key in ("List-Unsubscribe", "List-Unsubscribe-Post"):
            if content.get("headers", {}).get(key):
                data["h:" + key] = content["headers"][key]
        if content.get("message_id"):
            data["h:Message-Id"] = content["message_id"]
        if content.get("in_reply_to"):
            data["h:In-Reply-To"] = content["in_reply_to"]
            data["h:References"] = " ".join(content["references"])
        files = [("attachment", (a["name"], base64.b64decode(a["contentBytes"]), a["contentType"]))
                 for a in content.get("attachments", [])]
        try:
            response = requests.post(url, auth=("api", self.config["api_key"]), data=data,
                                     files=files, timeout=30, allow_redirects=False)
            if response.status_code != 200:
                self.set_last_exception(f"Mailgun HTTP {response.status_code}")
                return Notification.Status.FAILED
            self.sent_provider_message_id = response.json()["id"]
            self.sent_message_id = content.get("message_id") or self.sent_provider_message_id
            return Notification.Status.SENT
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            self.set_last_exception(f"Mailgun delivery error ({type(exc).__name__})")
            return Notification.Status.FAILED

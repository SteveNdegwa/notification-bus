"""Server-to-server delivery using a self-hosted DJMail installation."""
from urllib.parse import urlsplit

import requests

from core.backend.providers.base_provider import BaseProvider
from core.models import Notification


class DJMailProvider(BaseProvider):
    def validate_config(self):
        endpoint = urlsplit(self.config.get("endpoint", ""))
        local = endpoint.hostname in ("127.0.0.1", "localhost", "::1")
        if (not self.config.get("api_key") or not endpoint.hostname or endpoint.username
                or endpoint.query or endpoint.fragment or endpoint.path != "/api/send/"
                or not (endpoint.scheme == "https" or (local and endpoint.scheme == "http"))):
            self.set_last_exception("Set the DJMail /api/send/ HTTPS endpoint and API key.")
            return False
        return True

    def send(self, recipients, content):
        if not self.validate_config():
            return Notification.Status.FAILED
        # DJMail addresses each envelope separately so blind copies stay private.
        addresses = list(recipients)
        for field in ("cc", "bcc"):
            values = content.get(field) or []
            addresses.extend(values.split(",") if isinstance(values, str) else values)
        payload = {
            "to": list(dict.fromkeys(address.strip() for address in addresses)),
            "subject": content["subject"],
            "message": content.get("text", "") if content.get("is_html") else content["message"],
            "html": content["message"] if content.get("is_html") else "",
            "attachments": content.get("attachments") or [],
            "reply_to": content.get("reply_to") or [],
        }
        try:
            response = requests.post(
                self.config["endpoint"], json=payload, timeout=30, allow_redirects=False,
                headers={"Authorization": f"Bearer {self.config['api_key']}"},
            )
            if response.status_code != 200:
                self.set_last_exception(f"DJMail returned HTTP {response.status_code}")
                return Notification.Status.FAILED
            data = response.json()
            results = data["results"]
            if (data.get("sandbox") or len(results) != len(payload["to"])
                    or any(item["status"] != "queued" for item in results)):
                self.set_last_exception("DJMail has not queued all recipients for live delivery.")
                return Notification.Status.FAILED
            self.sent_provider_message_id = str(results[0]["id"])
            return Notification.Status.SENT
        except (requests.RequestException, ValueError, TypeError, KeyError, IndexError) as exc:
            self.set_last_exception(f"DJMail response error ({type(exc).__name__})")
            return Notification.Status.FAILED

from abc import ABC, abstractmethod
from email.utils import formataddr, parseaddr
from typing import Dict, List

from django.conf import settings


def sender_address(from_address: str) -> str:
    """Bare address from a configured sender ("Name <a@b>" or "a@b"), or the raw value if unparseable."""
    return parseaddr(from_address or "")[1] or from_address or ""


def branded_from(from_address: str) -> str:
    """
    From header using the platform display name (settings.EMAIL_FROM_NAME) and the
    configured address. Any display name stored in the provider config is replaced.
    An empty or unparseable address is returned unchanged.
    """
    address = parseaddr(from_address or "")[1]
    if not address:
        return from_address or ""
    return formataddr((settings.EMAIL_FROM_NAME, address))


class BaseProvider(ABC):
    """
    Abstract base class for all notification providers (e.g., SMTP, Twilio, Firebase)
    """

    supports_email_threads = False

    def __init__(self, provider_config: dict):
        # Store configuration dictionary (e.g., API keys, host, port)
        self.config = provider_config
        self.last_exception = ""
        self.sent_message_id = ""
        self.sent_provider_message_id = ""

    def set_last_exception(self, error) -> str:
        """
        Store the provider failure reason so callers can persist it.
        """
        self.last_exception = str(error)
        return self.last_exception

    @abstractmethod
    def validate_config(self) -> bool:
        """
        Check if all necessary configuration values are present and valid.
        This prevents runtime errors due to missing credentials or settings.
        """
        pass

    @abstractmethod
    def send(self, recipients: List[str], content: Dict[str, str]) -> str:
        """
        Send the notification to the recipient with the given content.
        Returns send notification status
        """
        pass

    def handle_callback(self, data: Dict, headers: Dict) -> Dict:
        """
        Process a provider callback.
        Providers that send callbacks should override this method.
        """
        raise NotImplementedError("Callback handling is not implemented for this provider.")

    def verify_callback_signature(self, data: Dict, headers: Dict) -> bool:
        """
        Verify a provider callback signature.
        Providers with custom signature schemes should override this method.
        """
        return True

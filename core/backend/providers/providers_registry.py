from core.backend.providers.djmail import DJMailProvider
from core.backend.providers.mailgun import MailgunProvider
from core.backend.providers.africas_talking_sms_provider import AfricasTalkingSMSProvider
from core.backend.providers.belio_sms_new_provider import BelioSmsNewProvider
from core.backend.providers.firebase_push_provider import FirebasePushProvider
from core.backend.providers.gmail_smtp_server import GmailSMTPServer
from core.backend.providers.outlook_mail_provider import OutlookMailProvider
from core.backend.providers.belio_sms_provider import BelioSMSProvider

PROVIDER_CLASSES = {
    "DJMailProvider": DJMailProvider,
    "MailgunProvider": MailgunProvider,
    "GmailSMTPServer": GmailSMTPServer,
    "OutlookMailProvider": OutlookMailProvider,
    "FirebasePushProvider": FirebasePushProvider,
    "AfricasTalkingSMSProvider": AfricasTalkingSMSProvider,
    "BelioSMSProvider": BelioSMSProvider,
    "BelioSmsNewProvider": BelioSmsNewProvider,
}

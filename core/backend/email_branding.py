"""
Wraps outgoing email in the origin system's brand (logo + accent colour).

The brand comes from the request context (``context["brand"]``) or, failing that, from the
calling System's ``email_logo_url``/``email_brand_color``. Brand values are data only: they are
validated and HTML-escaped, never rendered as template code.
"""
import html
import re
from typing import Dict, Optional

from django.utils.html import format_html, linebreaks, strip_tags
from django.utils.safestring import mark_safe

DEFAULT_COLOR = "#0284c7"
LOGO_HEIGHT = 36
COLOR_PATTERN = re.compile(r"^#[0-9a-fA-F]{6}$")
URL_PATTERN = re.compile(r"^https?://[^\s\"'<>]+$", re.IGNORECASE)
FULL_DOCUMENT = re.compile(r"<(html|body)\b", re.IGNORECASE)
BODY_TAG = re.compile(r"<body\b[^>]*>", re.IGNORECASE)
FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"


def _url(value) -> str:
    return value if isinstance(value, str) and len(value) <= 2048 and URL_PATTERN.match(value) else ""


def _width(value) -> Optional[int]:
    """Logo width in px: a positive int or digit string of 1-600, anything else is ignored."""
    if isinstance(value, str) and value.isdigit() and value.isascii():
        value = int(value)
    return value if type(value) is int and 1 <= value <= 600 else None


def resolve_brand(context, system) -> Optional[Dict[str, str]]:
    """Context brand if valid with a logo, else the System's logo fields, else ``None``."""
    brand = context.get("brand") if isinstance(context, dict) else None
    strings = isinstance(brand, dict) and all(isinstance(v, str) for k, v in brand.items() if k != "width")
    if strings and _url(brand.get("logo_url")):
        color = brand.get("color", "")
        return {
            "name": brand.get("name", "").strip() or (system.name if system else ""),
            "logo_url": brand["logo_url"],
            "color": color if COLOR_PATTERN.match(color) else DEFAULT_COLOR,
            "url": _url(brand.get("url")),
            "width": _width(brand.get("width")),
        }
    if system and _url(system.email_logo_url):
        color = system.email_brand_color or ""
        return {
            "name": system.name,
            "logo_url": system.email_logo_url,
            "color": color if COLOR_PATTERN.match(color) else DEFAULT_COLOR,
            "url": "",
            "width": _width(system.email_logo_width),
        }
    return None


def logo_header(brand: Dict[str, str]) -> str:
    """Logo row and thin accent rule, as a self-contained 600px table."""
    if brand.get("width"):
        # A known width keeps the aspect ratio in clients that ignore max-width (Outlook desktop).
        width = brand["width"]
        size = format_html('width="{}" style="display:block;width:{}px;height:auto;max-width:100%;', width, width)
    else:
        size = format_html(
            'height="{}" style="display:block;height:{}px;width:auto;max-width:220px;', LOGO_HEIGHT, LOGO_HEIGHT)
    logo = format_html(
        '<img src="{}" alt="{}" {}border:0;outline:none;text-decoration:none;" border="0">',
        brand["logo_url"], brand["name"], size,
    )
    if brand["url"]:
        logo = format_html('<a href="{}" target="_blank" style="text-decoration:none;">{}</a>', brand["url"], logo)
    return format_html(
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        'style="max-width:600px;margin:0 auto;">'
        '<tr><td style="padding:24px 32px 16px 32px;">{}</td></tr>'
        '<tr><td style="padding:0 32px;"><div style="height:2px;line-height:2px;font-size:0;'
        'background-color:{};">&nbsp;</div></td></tr>'
        '</table>',
        logo, brand["color"],
    )


def layout(brand: Dict[str, str], body_html: str) -> str:
    """Full email document: white card on a light grey background with the logo header.
    ``body_html`` is inserted as-is, so callers must pass HTML (escape plain text first)."""
    return format_html(
        '<!DOCTYPE html><html><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1"></head>'
        '<body style="margin:0;padding:0;background-color:#f4f6f8;">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        'style="background-color:#f4f6f8;"><tr><td align="center" style="padding:24px 12px;">'
        '<table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0" '
        'style="width:100%;max-width:600px;background-color:#ffffff;border:1px solid #e5e7eb;border-radius:8px;">'
        '<tr><td>{}</td></tr>'
        '<tr><td style="padding:24px 32px 32px 32px;font-family:' + FONT + ';font-size:15px;line-height:1.6;color:#1f2937;">'
        '{}</td></tr>'
        '</table></td></tr></table></body></html>',
        logo_header(brand), mark_safe(body_html),  # body_html is already HTML (escaped text or caller HTML)
    )


def html_to_text(message: str) -> str:
    return html.unescape(strip_tags(message)).strip()


def apply_brand(content: Dict, brand: Optional[Dict[str, str]]) -> Dict:
    """
    Brands ``content`` (``message``/``is_html``/``text``) in place and returns it.

    Plain text is escaped into the layout and kept as the text alternative; HTML fragments are
    wrapped; full documents get the logo header after ``<body>`` unless they already show the logo.
    """
    if not brand:
        return content
    message = content.get("message") or ""
    if not content.get("is_html"):
        content.update(message=layout(brand, linebreaks(message, autoescape=True)), is_html=True, text=message)
    elif not FULL_DOCUMENT.search(message):
        content.update(message=layout(brand, message), text=content.get("text") or html_to_text(message))
    elif brand["logo_url"] not in message and html.escape(brand["logo_url"]) not in message:
        match = BODY_TAG.search(message)
        if match:
            content["message"] = message[:match.end()] + logo_header(brand) + message[match.end():]
    return content

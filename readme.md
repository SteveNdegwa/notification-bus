
## Mailgun delivery

Run `python manage.py setup_mailgun` once. This creates a disabled provider and configuration definitions.
Re-running preserves existing credentials and activation. In Django admin at `/cia/`, create a provider
configuration under Mailgun and add entries for `domain` (verified sending domain), `api_key` (Mailgun sending key),
`from_address`, optional `region` (`us` or `eu`, defaults to US) and optional `reply_to`.
Restrict the provider and configuration to the intended systems, select priority and enable both.
Keep the sending key separate from the API keys assigned to caller systems.

For email, active organisation, system and global templates take precedence in that order.
Callers may include rendered subject and body in the existing send endpoint's context.

```json
{"notification_type":"email","template":"welcome","recipients":["user@example.org"],
 "context":{"name":"Ari","origin_email":{"subject":"Welcome","message":"Hello Ari","html":"<p>Hello Ari</p>"}}}
```

If the code is missing or unresolved, Notify uses the rendered content literally.
Flat context fields `subject`, `message` and `html` are also accepted. Include text or HTML and
a subject unless the thread supplies one. HTTP attachments must be inline objects.
SMS and push still need their own templates.

## Sender name

Every email shows the display name "Tanzira Notifications". Gmail SMTP and Mailgun build the From header
from the `EMAIL_FROM_NAME` setting (environment variable, default `Tanzira Notifications`) and the address in
the configuration's `from_address`; any display name stored in `from_address` is ignored. The SMTP envelope
sender is the bare address. DJMail uses its own `DEFAULT_FROM_EMAIL`, so set the name there. Outlook (Graph)
sends as the mailbox, so its name is the mailbox display name in Microsoft 365.

## Email branding

Every email carries the calling system's logo. Callers may send a brand block in the context:

```json
"brand":{"name":"RentWave","logo_url":"https://example.org/logo.png","color":"#0284c7","url":"https://example.org","width":180}
```

`logo_url` (absolute http/https PNG) is required; `color` (`#rrggbb`), `url` and `width` are optional.
`width` is the logo's display width in px (1-600, int or digit string); when set, the image gets a `width`
attribute instead of a fixed 36px height, so wide logos scale correctly in Outlook. Other values must be
strings and are escaped, never rendered as template code; an invalid brand is ignored. Without a valid
brand, the System's `email_logo_url`, `email_logo_width` and `email_brand_color` (set in admin) are used with
the System name. Plain text and HTML fragments are wrapped in a branded layout with a plain-text alternative. Full HTML documents get
a logo header after `<body>` unless they already contain the logo URL. With no logo at all, email is unchanged.

## Self-hosted DJMail

Run `python manage.py setup_djmail` to register a disabled DJMail provider. Create a scoped
configuration with `endpoint` (the full HTTPS URL ending in /api/send/) and `api_key`
(the DJMail server's MAIL_API_KEY). Enable both configuration and provider when ready.
DJMail controls the sender address and name (its `DEFAULT_FROM_EMAIL`). Copies are delivered as separate envelopes.
Only live queued messages count as sent. For sandbox tests, isolate the test system from
all other providers so fallback delivery cannot contact actual recipients.

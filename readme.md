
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

## Self-hosted DJMail

Run `python manage.py setup_djmail` to register a disabled DJMail provider. Create a scoped
configuration with `endpoint` (the full HTTPS URL ending in /api/send/) and `api_key`
(the DJMail server's MAIL_API_KEY). Enable both configuration and provider when ready.
DJMail controls the sender address. Copies are delivered as separate envelopes.
Only live queued messages count as sent. For sandbox tests, isolate the test system from
all other providers so fallback delivery cannot contact actual recipients.

# Security Policy

If you find a vulnerability, please do not disclose it publicly until it is fixed.

## How to report

Preferred channel: **GitHub Security Advisory (private report)**.

1. Open the form:  
   `https://github.com/SasukeSagara/link2media-bot/security/advisories/new`
2. Fill in the issue details.
3. Include reproduction steps and impact assessment.

If private advisory is temporarily unavailable, open a regular GitHub issue
without technical vulnerability details and ask to continue via
private advisory.

## What to include in a report

- A short vulnerability description.
- Reproduction steps (PoC, if possible).
- Impact assessment and affected versions.
- Possible workaround or proposed fix.

## Operational recommendations

- Store `BOT_TOKEN` only in secrets/environment variables.
- Restrict access via `ALLOWED_USER_IDS` if the bot is not public.
- Keep dependencies updated (`yt-dlp`, `python-telegram-bot`).

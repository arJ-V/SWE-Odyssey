# Onboarding a partner's report bot

Partners pull finance reports and exports from the legacy report routes (`/legacy/reports/<name>`,
`/legacy/export/<name>`), which reports-svc serves for the tenant in the `tenant` query parameter.
Bots authenticate with HTTP Basic; each bot has its own login and its own rate allowance.

1. Create the login for the partner's tenant:
   `tools/basic_user.sh add <tenant>-<purpose> <tenant> <contact email>` prints the password once.
   Send it to the contact through the secrets channel, never by email.
2. The bot calls `GET /legacy/reports/<name>` with Basic credentials. It need not send `tenant`:
   the gateway sets it to the bot's own tenant.
3. Check it works: `PARTNER_PASSWORD=... tools/partner_report.sh <login> 'Q3/2026'`.
4. Rotation: `tools/basic_user.sh passwd <login>`; offboarding: `tools/basic_user.sh remove
   <login>`.

Report names contain `/`; the bot sends it encoded (`Q3%2F2026`).

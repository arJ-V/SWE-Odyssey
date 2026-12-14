We told partners a year ago that HTTP Basic would go; it goes now.

No route accepts Basic any more: a request with Basic credentials gets 401 with our error code
`token_required` and `WWW-Authenticate: Bearer`, and the Basic user table and everything that
manages it are removed. Each partner's report bot moves to a child of its tenant's integration
token, limited to `/legacy/` and labelled with the bot's login; update the onboarding runbook to say
how. For the partners nothing else changes.

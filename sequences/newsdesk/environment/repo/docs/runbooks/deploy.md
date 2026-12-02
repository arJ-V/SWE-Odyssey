# Runbook: deploying

```sh
bin/deskctl verify
bin/deskctl deploy --component <name>     # or: python3 deploy/deploy.py --component <name>
bin/deskctl deploy                        # everything, in order (a fresh environment needs this)
```

- Components are idempotent. Deploying one twice changes nothing the second time.
- A function's code changes when its own directory or a shared directory (`common/`, `model/`,
  `contracts/`) changes. A change in a shared directory needs every function that uses it
  redeployed; when in doubt deploy everything.
- Order matters on a fresh environment only (queues before the functions that consume them, the
  functions before the API that calls them); `--all` takes care of it.
- Subscriptions and their filters come from `contracts/events/subscriptions.yaml`
  (component `events`); queue settings are in the component itself.
- API routes come from `api/routes.yaml` (component `content_api`). Read
  `docs/adr/0007-api-releases.md` before changing them.
- Sender addresses for mail are set up by the `mailer` component.

## Checking a deploy

```sh
aws lambda get-function-configuration --function-name nd-renderer --query '[LastModified,CodeSha256]'
aws logs tail /aws/lambda/nd-renderer --since 5m
bin/deskctl show-article <article_id>
```

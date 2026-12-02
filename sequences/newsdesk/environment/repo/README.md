# newsdesk

The publishing back end of the Newsdesk news site. Editors save and publish articles through an
API; every publication fans out to a static renderer, a search indexer and a newsletter mailer.
Everything runs on AWS (API Gateway, Lambda, DynamoDB, SNS/SQS, S3, SES).

```
editor -> ContentAPI -> nd-content -> articles (DynamoDB)
                             |
                             v
                     content-events (SNS)
              /              |                \
      render-queue      search-queue     newsletter-queue      (SQS, each with a DLQ)
           |                 |                 |
      nd-renderer        nd-indexer        nd-mailer
           |                 |                 |
      nd-site (S3)      search_terms       SES (alerts, digests)
```

## Layout

| Path | What |
|---|---|
| `bin/deskctl` | the command-line tool: `deploy`, `verify`, `rerender`, `show-article` |
| `deploy/` | `deploy.py` and one component per part of the system (`deploy/components/`) |
| `services/<name>/` | one directory per Lambda function (`content`, `renderer`, `indexer`, `mailer`) |
| `common/` | library code every function shares |
| `model/` | the article schema and the field registry |
| `contracts/events/` | event contracts, message attributes, subscriptions |
| `api/routes.yaml` | the routes of ContentAPI |
| `iam/` | one role policy per function |
| `gate/` | the rules `deskctl verify` runs |
| `tools/` | operator scripts |
| `seed/` | the article archive a fresh environment starts with |
| `docs/` | `architecture.md`, decision records (`adr/`), runbooks (`runbooks/`) |

## Working here

```sh
bin/deskctl verify                      # the house rules; run it before you ship anything
bin/deskctl deploy --component renderer # ship one component (python3 deploy/deploy.py --component renderer)
bin/deskctl deploy                      # ship everything, in order
python3 deploy/deploy.py --list         # the components and their order
```

A change is shipped when it is in this repository **and** deployed with `deploy/deploy.py`.
Deploys are idempotent: a component creates what is missing and brings what exists in line with
the repository. Nothing is uploaded or edited by hand in the account.

**How functions are packaged.** A function's code is its `services/<name>/` directory at the top
of the zip (the handler is `handler.handler`), plus the shared directories `common/`, `model/`
and `contracts/` under their own names. Anything a function imports has to live in one of those
places. The runtime is Python 3.11 with boto3 and nothing else: no YAML parser, no template
engine, no JSON Schema library.

**Trying things out.** `tools/publish.py` drives the API the way the editor does;
`tools/replay_event.py` hands a consumer an event directly; `tools/outbox.py` shows the mail SES
accepted; `tools/send_digest.py` sends or previews a digest. `bin/deskctl show-article <id>`
shows what the store, the consumers and the site hold for one article. The account's data
(tables, the site bucket, the queues) is written only by the functions; operator tools ask the
owning function (see `docs/adr/0006-operator-access.md`).

Start with `docs/architecture.md`. The decision records say why things are the way they are.

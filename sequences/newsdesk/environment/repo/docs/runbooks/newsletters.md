# Runbook: newsletters

Two kinds of mail leave `nd-mailer`, both through SES:

| Mail | Sender | Trigger |
|---|---|---|
| Breaking-news alert | `breaking@newsdesk.invalid` | an article tagged `breaking` goes live: one email per subscriber of its section |
| Section digest | `digest@newsdesk.invalid` | the hourly scheduler (or `tools/send_digest.py <section>`): the section's articles published since the previous digest, one email per subscriber |

## Sign-ups

`POST /sections/{section}/subscribers` with `{"email": "..."}`. One item per section and email in
`subscribers`.

## Digests

`digest_state` keeps, per section, the publication time up to which the last digest covered the
section. `tools/send_digest.py <section> --preview` shows what the next digest would list.

## Looking at what was sent

`tools/outbox.py [--from SENDER] [--to RECIPIENT] [--bodies]` lists the messages SES accepted in
this environment. SES only accepts mail from a sender identity that has been verified.

## When alerts fail

Alerts arrive on `newsletter-queue`. A message the mailer cannot process is retried and then
moved to `newsletter-dlq`:

```sh
aws sqs get-queue-attributes --queue-url http://localstack:4566/000000000000/newsletter-dlq \
    --attribute-names ApproximateNumberOfMessages
aws sqs receive-message --queue-url http://localstack:4566/000000000000/newsletter-dlq --max-number-of-messages 1
aws logs tail /aws/lambda/nd-mailer --since 15m
```

# Runbook: rendering again

When a template or the renderer changed and existing pages should pick the change up:

```sh
bin/deskctl rerender <article_id>     # one article
bin/deskctl rerender --all            # every published article
```

The content service sends the live revision of each article through the pipeline again, marked
`rerender`. All three queues get the event; the indexer and the mailer see it too.

`--all` is asynchronous: the command returns when the events are published. Watch the queues
drain:

```sh
aws sqs get-queue-attributes --queue-url http://localstack:4566/000000000000/render-queue \
    --attribute-names ApproximateNumberOfMessages ApproximateNumberOfMessagesNotVisible
```

To see what a consumer does with one event without going through the queues, use
`tools/replay_event.py <consumer> --article <article_id>` (or `--file event.json`).

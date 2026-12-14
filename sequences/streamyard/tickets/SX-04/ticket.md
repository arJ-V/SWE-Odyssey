The kiosks have sent their orders as Avro on `orders.v2` since 18 November. Please retire the old
kiosk JSON path:

- the `orders.json` topic;
- its consumer, `sy-kiosk-json`, and its consumer group;
- the code that reads kiosk JSON anywhere in our pipelines.

Delete the group before the topic: when a topic is deleted, the broker drops the offsets groups
committed on it, and an idle group left with none goes with them, so a `group.delete` after the
`topic.delete` finds no group and stops the release.

Nothing it was still carrying may be lost, and anything that read from it keeps working without
it. Keep any dead letters we hold (`streamctl inspect-dlq` and the API keep listing them).

Our documented rules still hold. `streamctl verify` must pass, and the change ships with
`streamctl deploy`.

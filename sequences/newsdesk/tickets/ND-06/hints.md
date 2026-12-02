# What you need to know for this one

- A subscription filter on a message attribute of type string array matches when any element of
  the array matches. A plain string attribute is compared as a whole.
- Without raw message delivery, what a queue receives from a topic is an envelope with the
  original message as a JSON string inside it; with raw delivery it is the message itself.
- The mail service refuses to send from an address that has not been verified as a sender in
  this environment.
- A message that a consumer fails on is received again; after the queue's redrive count it moves
  to the dead-letter queue. A consumer that catches an error and carries on has not failed.
- The house way to make a consumer idempotent is the per-consumer, per-article revision state that
  the renderer and the indexer use.
- Handing the mailer an event directly bypasses the topic, the filter and the queue.

# What a teammate would tell you first

- **Event envelope.** Every event type needs a schema at `schemas/<type>/v<N>.json`, and a
  consumer's `service.yaml` lists the types it consumes and the envelope versions it accepts.
  Without a schema the enricher treats the type as unknown.
- **Status graph.** A status is not just a node in `model/status_graph.yaml`. `gridctl verify`
  also wants it in the tracking API's presentation map, in the notifier's templates (under the
  status's legacy code while the graph declares one) and an event schema directory for it. An
  event that would follow an edge the graph does not have is quarantined with
  `illegal_transition` and never written; a late event is history only and is not checked.
- **Waiting.** SQS will not delay a message for more than 900 seconds and production windows are
  hours, so nothing here waits on a queue delay (`gridctl verify` rejects code that sets one).
  A wait is a Step Functions execution with a Wait state; its length is a parameter in
  `config/params.yaml`; the execution is named after what it waits for, so starting it again
  for the same event is harmless.
- **How the notifier is wired.** The projector publishes status messages through
  `common/publisher.py`; `notify-queue` and `billing-queue` are subscribed to the topic as
  `config/subscriptions.yaml` says. Anything else that announces something about a parcel
  should publish through the same publisher.
- `common/`, `model/`, `schemas/` and `config/` are packaged into every function: deploy all
  components after changing them. A new component is a new module in `deploy/components/`.

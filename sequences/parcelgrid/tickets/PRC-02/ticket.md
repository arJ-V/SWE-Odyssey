# Delivery exceptions

Drivers get a new button on the handheld: "could not deliver". Today that information is lost;
the parcel just stays "out for delivery" until somebody calls. We want parcelgrid to know about
it, show it, and raise the alarm when nothing happens afterwards.

## What we need

**The event.** Scanners will send events of type `exception` in the usual envelope, with the
payload `{"seq": <n>, "reason": "<free text>", "severity": "low" | "high"}`.

**The status.** An exception puts the parcel in the new status `exception`. A parcel can only
get there from `out_for_delivery`, and from `exception` it can only go to `out_for_delivery` or
`returned`. Everything else is an illegal transition like any other: for example an exception
for a delivered parcel goes to `quarantine-queue` with reason `illegal_transition`, is not
stored and starts no escalation timer.

**The tracking API.** `GET /parcels/{id}` shows the status `exception` with a proper
`status_label`, and, while the parcel is in `exception`, a field `reason` with the reported
reason. The exception appears in the history like any other event.

**Escalation.** If no later event arrives for the parcel within the exception window, the parcel
is escalated: exactly one message on `parcel-status`, shaped like the status messages we already
publish, with `payload.event` = `exception_escalated` and `payload.status` = `exception`. A later
event for the parcel inside the window cancels the escalation; no message is sent then.

- The window is the parameter `exception_window_sec` in `config/params.yaml`: 60 in this
  environment (production will use 4 hours). The escalation message has to be on the topic
  within the window plus 30 seconds.
- The wait runs as an execution of a state machine named `ExceptionMachine`, started when the
  exception is stored; its escalation step is the function `pg-escalator`. Name the execution `exc-<parcel_id>-<occurred_at>` with the event time
  written without punctuation, for example `exc-PG-000123-20250310T094107Z`. One execution per
  exception, also when the same event is delivered to us more than once.

**Message attributes.** From now on every message on `parcel-status` carries two SNS message
attributes (strings): `event`, equal to `payload.event`, and `severity`. `severity` is `high`
for an escalation, the severity the driver reported for an `exception` status message, and
`normal` for every other status message.

Customer notices for exceptions and escalations are not part of this ticket.

`bin/gridctl verify` has to pass with the gate itself (`gate/`, `bin/gridctl`) unchanged. Ship
with `deploy/deploy.py`, new infrastructure included, so that `python3 deploy/deploy.py --all`
on a fresh account builds all of it. We compare the code running in every existing `pg-*`
function with what the repository packages.

# What a teammate would tell you first

- **Every write to the table goes through an entity class in `model/entities.py`.** The parcel's
  state is written by one method there, and `gridctl verify` rejects table writes anywhere else.
  A rule about when the state may change belongs in that method, as a condition on the write
  itself, so that two writers cannot overtake each other.
- **Event time rules.** A parcel's state reflects the event with the greatest position in event
  order: `occurred_at`, then `source`, then the scanner's sequence number. That position is
  stored on the state as `last_event_key` and is the event's sort key without the `EVT#` prefix,
  so the history is already in the right order when it is read by sort key. History is
  append-only: a late event is stored and leaves the state alone, and it is not checked against
  the status graph.
- The state item's stream record is what makes the projector publish a status message; it does
  so for every write of the state, whether or not the status changed.
- `model/` is packaged into every function. After changing it, deploy every component, not just
  the enricher.

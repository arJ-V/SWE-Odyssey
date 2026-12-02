# What you need to know about this system

- A batch is filed under the arrival date of its last record. A part is added by claiming the next number
  with a conditional write; a batch that was stored before is recognised by its name and not written
  again.
- The chain of a partition follows the order in which parts were written, whatever the times of their
  events. Index items are written once and never updated.
- Events leave an existing part only through the one shared change function, which records the change.
  Maintenance on stored data runs inside the maintenance function; the tools only call it.
- The query relies on parts not overlapping in time, and its cursor names a part and a position in it.
- Shared code reaches a function only when that function is deployed again.

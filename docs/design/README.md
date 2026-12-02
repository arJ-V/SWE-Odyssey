# Sequence designs

The design each chain sequence in `sequences/` was built from: the system, its house mechanisms,
the platform facts it relies on, and one specification per ticket.

| File | What it is |
|---|---|
| `<sequence>/SEQUENCE.md` | Components at the base, house mechanisms (`H*`), platform facts (`P*`), the chain |
| `<sequence>/tickets/<ID>.md` | Request, reference change, checks and known-bad variants of one ticket |
| `<sequence>/sequence.toml` | Draft of the sequence definition |
| `BUILD.md` | How a design is turned into a runnable sequence, phase by phase |
| `TOOLING.md` | The chain tooling the build relies on (implemented; described in `docs/SPEC.md`, section 12) |

The principles behind the designs are in [`docs/PRINCIPLES.md`](../docs/PRINCIPLES.md). Where a
built sequence departs from its design, its own `README.md` says so. Nothing in this directory
reaches a task: a compiled task holds only the sequence's `environment/` and, after the agent's
turn, the ticket's grader.

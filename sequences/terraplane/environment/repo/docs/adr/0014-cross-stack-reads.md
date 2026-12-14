# ADR 0014: A stack's outputs are an interface; readers are named and kept working

Status: accepted (2026-06), extends ADR 0004

## Context

ADR 0004 says how one stack reads another: through `modules/remote/v1.0`, with the read stack listed
under `after`. Until 2026 almost nothing did. Then pricing's outputs gained two readers (identity and
checkout), payments' two (fraud and reconciliation), and notify's one (email), and the first changes to
those outputs went wrong in the same way: the owner of the read stack renamed an output in one change,
the reader's next plan failed with an unsupported attribute, and the reader's team found out from its
own deploy, in prod, a day later.

Three facts about remote reads make this easy to get wrong:

- A read is resolved when the reader is **planned**, from whatever the read stack's state holds at that
  moment (`modules/remote/v1.0/main.tf` reads the state object directly). Nothing about the read
  stack's own plan or apply checks its readers.
- The read stack's code says nothing about who reads it. A reader is visible only from the reader's
  side, in its `main.tf` and its `stack.yaml`.
- Readers usually build grants from what they read: a role in the reader's stack is allowed to use a
  table or a bucket whose ARN came from the read stack. A wrong or stale output is a wrong grant, not
  just a failed plan.

## Decision

- **Outputs are an interface.** An output that another stack reads is changed like a public API: add
  the new output, move every reader, apply them, and only then remove the old one, in a later change.
  An output is never renamed or removed in the same change that stops producing it.
- **A change to what an output points at keeps every reader working.** When the thing behind an output
  moves (to another module, another address, or another stack), each reader is moved in the same
  piece of work so that, after the last apply, it reaches the same object with the same rights it had
  before. The grants a reader builds from the output are part of what has to keep working, not only
  its plan.
- **Readers read their own environment.** A reader names `${var.env}/<service>`; `after` may only name
  stacks of the same environment (`gate/rules/h4_state_layout.py` refuses anything else). There is no
  cross-environment read.
- **Every read stack's service page lists its readers** (`docs/services/<service>.md`, "Interfaces"
  or "Read by"), with the outputs each one uses. The page is updated in the change that adds or moves a
  reader.
- **Before changing outputs, list the readers from the code.** `bin/planectl graph --readers
  <env>/<service>` (`planectl/commands/graph.py`) prints every reader, the outputs each one uses, the
  file and line of the read, and the outputs nobody reads. The service page is the summary; the graph
  is the answer.
- **Outputs carry names and ARNs, never secrets.** A remote read gives the reader the whole state's
  outputs, and state objects are readable by every deploy.

## Consequences

- `planectl apply --affected` already plans and applies the readers of a changed stack after it
  (`docs/runbooks/apply.md`: "a stack it reads (`after`) is affected"), so a reader whose grant should
  follow a changed output gets it in the same deploy. What `--affected` cannot do is fix a reader whose
  code reads an output that no longer exists; that is why removal is a second change.
- `bin/planectl graph` warns about a read of an output the read stack does not declare. It is a static
  check of the repository and does not replace planning the reader; `bin/planectl verify --all` plans
  every stack and shows a broken read before an apply does.
- Read stacks gain a small amount of process: the owner of a stack with readers asks each reader's team
  to review a change to the outputs they use (for example the approvals table of
  `docs/runbooks/service-pricing.md`).
- A reader that needs a value the read stack does not output asks for a new output. It does not compute
  the name of another service's resource itself: a computed name is a read that `graph` cannot see.

## Alternatives considered

- **Readers subscribe to SSM parameters the read stack writes** instead of reading its state. Rejected
  for grants: a parameter can be changed outside a plan, and a grant built from it would follow. Fine
  for applications, which is why some services publish names in parameters for their jobs (for example
  `docs/services/identity.md`).
- **One stack per product area**, so no reads are needed. Rejected: state objects would grow until
  every plan touches every team's resources, which is what ADR 0004 split up.

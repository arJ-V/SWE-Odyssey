# Data card: tickets

Source `tickets`: help-desk tickets, exported by the support desk (`raw/tickets/<date>/`), one
record per ticket (`id`, `subject`, `body`, `status`, `queue`, `meta`). Key `tickets:<ticket id>`.
Licence policy `internal`. Exact duplicate removal only (many tickets follow templates and differ
in a name or a number; they are distinct tickets). Eval split 10 %.

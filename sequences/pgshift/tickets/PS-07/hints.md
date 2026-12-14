- The month-end export (`bin/exporter --month`, `Statements::Export`) reads customers, orders and invoices
  in one REPEATABLE READ transaction for the whole run and renders every statement inside it, at the
  print vendor's pace of 50 ms a statement (`config.x.statements.pace`), so a large month takes minutes.
- On the replica a long reader holds replay back: a release's replayed lock waits behind it, vacuum
  cleanup conflicts with its snapshot (`hot_standby_feedback` is off), and after 30 s the replica cancels
  it (`max_standby_streaming_delay`). While replay waits, the replica falls behind, and a partner's
  read 2 seconds after its own write comes from a replica that has not got it yet.
- Every reading-role session gives up on a lock after half a second (the rule written for releases that
  froze reads); a read that gives up has to be read again.
- An issued invoice and the order it bills never change (ADR 0007); a statement shows the customer's
  trading name as it is when the statement is made.
- A process's database URLs and pooling settings are its entry in `config/processes.yml`; a process on
  the transaction pool carries the pooling variable beside its URL, as web's does.
- The run record (`export_runs`) is a write: it belongs on the primary.
- The statements' balance brought forward joins credit control's cache, `customer_balances`, which
  production keeps UNLOGGED (the DBAs, 2026): the replica cannot read it at all (0A000, `cannot access
  temporary or unlogged relations during recovery`). Reading it again never helps; it is a few hundred rows.
- The transaction pool ends a transaction left idle for 5 s.

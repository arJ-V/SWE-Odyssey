# ADR 0021: Admin socket protocol, version 2

Status: accepted (2026-09); the bridge's handler switch is the platform lead's call (see
Consequences)

## Context

ADR 0010 gives the warehouse file one owner. While the bridge runs, every read goes through its
admin socket (`.cdc/admin.sock`). Version 1 of the socket's protocol (`AdminSocket.kt`) is one
line of SQL in and `OK` plus tab-separated text out. It was written for `cdcctl wh query` in an
afternoon after the 2025-03 lock incident. It has served for eighteen months, and it has four
faults that each cost someone an hour:

- **No deadline.** A careless `SELECT * FROM hist.invoices_changes` holds the operator's terminal
  until it finishes, and the bridge's process does the work the whole time.
- **Ambiguous text.** NULL prints as the word `NULL`, so a ticket subject "NULL" and a missing
  subject look the same. A value holding a tab or a newline breaks across cells.
- **No size bound.** An answer of a million rows is built in the bridge's memory before the first
  byte is sent.
- **Shared connection.** The handler reads on the connection the applier writes through, so a read
  can see a batch the applier has not committed yet.

We wanted to fix these without a flag day. Every working tree, rehearsal and script talks to the
socket, and a bridge from the previous release must still answer the new `cdcctl`.

## Decision

Version 2 (`AdminProtocol.kt` in `modules/warehouse`) uses the same socket and the same one-line
framing. It is chosen per request by a leading comment, which a version 1 handler passes to DuckDB
as part of the SQL and ignores:

```
request   /*cdc-admin v2 timeout_ms=30000 max_rows=1000*/ SELECT ...
answer    OK v2
          <names, escaped, tab-separated>
          <one line per row, escaped; NULL is \N>
          #end rows=<n> truncated=<0|1> elapsed_ms=<ms>
failure   ERROR v2 <timeout|sql|request>
          <message>
```

1. **Cells use COPY-text escaping.** Backslash, tab, newline and carriage return are escaped, and
   NULL is `\N` (`AdminEscape`). This is the same convention as Postgres' `COPY ... TO STDOUT`, so
   tools that already parse that format parse ours.
2. **Every request has a deadline.** The handler cancels the statement when the deadline passes
   (`TimedQuery.kt`). DuckDB 1.1.3's JDBC driver ignores `setQueryTimeout`, so the deadline is a
   timer that calls `Statement.cancel()`. The client (`AdminClient.kt`) stops waiting a little
   after the deadline, so it is bounded even against a version 1 handler, which runs the statement
   to its end.
3. **Every answer is capped.** `max_rows` stops the read, and the trailer says `truncated=1`.
   The handler has its own ceiling (`AdminLimits`), whatever the request asks for.
4. **Reads run on a duplicate connection.** Each version 2 request runs on a `duplicate()` of the
   bridge's connection. It sees committed batches only, and a cancel interrupts that duplicate,
   never the applier's connection.
5. **Version 1 is answered byte for byte as before.** A request without the leading comment gets
   exactly the old answer. `AdminProtocolTest` checks both directions: an old client against the
   new handler, and a new client against the old one.
6. **The socket's state is told apart.** A path with no socket means no bridge. A socket file that
   no process answers is `STALE`: a bridge was killed without removing it. A socket that answers
   is `LIVE`. Tools say which one they found (`SocketState`). A stale socket is not an error to
   retry: the bridge is down.

Still not in the protocol: authentication (the socket is a file in the working tree, protected
by its permissions), writes (ADR 0010: the socket serves reads), and streaming answers (an answer
is sent whole, at the end; `max_rows` bounds it).

## Consequences

- `cdcctl` speaks version 2 everywhere: the inspection tools (ADR 0022), `lag --history` and the
  metrics collector. Against a bridge from before this release, it falls back to waiting out its
  own deadline.
- The bridge serves version 2 once `BridgeMain.kt` hands the socket server an `AdminHandler`
  instead of the version 1 handler. That switch also changes what a read sees while a batch is
  open (committed state only, rule 4). It ships as its own release with a line in the changelog,
  so anyone whose script read in-flight rows can find out why it changed.
- The metrics endpoint (ADR 0028) uses an `AdminHandler` of its own in the bridge's process, so it
  has rule 4's isolation whichever handler the socket runs.
- A tool that needs more than a capped answer (a full table) is a sign it should run with the
  bridge stopped against the file, or be a mart or an export.

# The ops console

`bin/dockctl` is also what ops use on a workspace's behalf: to look at a workspace, its people, their
sessions and API tokens, and to make the few changes a workspace cannot make itself. The console
talks to the database as the identity in your `PG*` environment; it needs the tree deployed
(`bin/dockctl deploy --all`) like every other `dockctl` command.

| Command | What it is for | Source |
|---|---|---|
| `workspaces list`, `workspaces show <slug>` | the first look: people by role, projects, extensions, tokens, the last change, API call and ops change | `tools/dockctl/workspaces.mjs` |
| `members list\|show\|add\|role\|remove` | a workspace's people; the membership changes ops make | `tools/dockctl/members.mjs` |
| `sessions list\|end\|prune` | who is signed in; signing a person out | `tools/dockctl/sessions.mjs` |
| `tokens list\|show\|requests\|unused\|revoke` | API tokens and the access log | `tools/dockctl/tokens.mjs` |
| `ext list\|enable\|disable` | extension switches (`extensions-ops.md`) | `tools/dockctl/db.mjs` |
| `activity <slug>`, `activity --ops` | the workspace's activity log; what ops changed | `tools/dockctl/ops.mjs` |
| `search stats\|reindex` | the search index (ADR 0013) | `tools/dockctl/search.mjs` |
| `worker` | the daily notification digest (ADR 0012) | `tools/dockctl/worker.mjs` |

Every list takes `--json` where a script will read it. Times are UTC, to the minute.

## The rules

1. **Every console write is recorded.** A write and its `ops_audit` row are one transaction
   (`tools/dockctl/lib/console.mjs`, `opsWrite`): the actor (`WD_OPS_ACTOR`, or your account), the
   action (`members.role`, `tokens.revoke`, `sessions.end`, ...), the workspace (`*` for a person's
   sessions), the target, the ticket and your note. `bin/dockctl activity --ops [<slug>]` reads it
   back. Nothing writes `ops_audit` by hand, and the console never writes a table without it.
2. **A write that changes someone's access names its ticket.** `members add|role|remove`,
   `tokens revoke` and `sessions end` refuse to run without `--ticket`, before they look anything
   up. Put the why in `--note`.
3. **The workspace does it first.** Owners and admins change roles on the Members page and revoke
   tokens on the Tokens page; those changes are in the workspace's own activity log, which its
   people read. The console is for what nobody in the workspace can do: the last owner left, an
   account moved to another address, a token must stop working tonight.
4. **A workspace always has an owner.** `members role` and `members remove` refuse to demote or
   remove the last one; make someone else owner first.
5. **Tokens belong to people.** `members remove` refuses while the person holds live API tokens in
   the workspace (`members show` lists them): revoke them first, at the request of the person or of
   someone who may manage the workspace's tokens.
6. **Data repairs are migrations, not console writes.** The console changes memberships, sessions,
   tokens and switches. A change to projects, tasks, settings or history ships as a migration,
   rehearsed (`migrations.md`, ADR 0008).

## Workspaces

`workspaces list [--match TEXT]` finds a workspace by slug or name. `workspaces show <slug>` is a
summary, not a report: counts, the switchable extensions as `ext list` shows them, live tokens, how
many members have a live session, and three times (the last recorded change, the last API call,
the last ops change). From there, `activity <slug> --since ...` says what changed and
`tokens requests <slug>` who called the API.

## Members

```
bin/dockctl members list <slug> [--role ROLE] [--match TEXT]
bin/dockctl members show <slug> <email>
bin/dockctl members add <slug> <email> <role> --ticket T [--note TEXT]
bin/dockctl members role <slug> <email> <role> --ticket T [--note TEXT]
bin/dockctl members remove <slug> <email> --ticket T [--note TEXT]
```

The person must be in the directory (`directory.users`); roles are the database's `member_role`
values. The console writes `memberships` directly, as the directory sync does for workspaces linked
to a directory group (`roles-and-permissions.md`). It does not go through the API, so these changes
are in `ops_audit`, not in the workspace's activity log, and nobody is notified.

## Sessions

`sessions list <slug> [--user EMAIL]` shows the live sessions of the workspace's members: when each
started, when it ends, and its id (the first characters of the stored hash; the cookie itself is
never stored). `sessions end <email> [--session ID]` signs the person out of every workspace at once
(or out of one session), for a lost or stolen device or an account that must stop now. Their API
tokens are separate credentials: revoke those too when that is the point. `sessions prune` deletes
sessions that have ended; it changes nothing for anyone.

## API tokens

```
bin/dockctl tokens list <slug> [--user EMAIL] [--all]
bin/dockctl tokens show <slug> <prefix>
bin/dockctl tokens requests <slug> [--token PREFIX] [--user EMAIL] [--auth token|session] [--since TIME] [--status 4xx]
bin/dockctl tokens unused <slug> [--days 90]
bin/dockctl tokens revoke <slug> <prefix> --by EMAIL --ticket T [--note TEXT]
```

A token is known by its prefix (`wdp_` and eight characters), as the Tokens page shows it; nobody can
read a bearer back (ADR 0009). The access log has every request made with a token and every request
to a command or an extension route, refused ones included, with the status it got.

`tokens revoke` acts for someone: `--by` is the person who asked, and must be the token's owner or
someone whose role holds `tokens.manage` (the permission map, `packages/shared/src/permissions.ts`).
The token row records them as the one who revoked it, as the Tokens page would; `ops_audit` records
you.

## Background jobs and the index

`bin/dockctl worker` sends the daily digests (one run: `--once`; `--dry-run` to see what would go).
Schedule it every few minutes; a second worker finds the advisory lock taken and stops.
`bin/dockctl search reindex <slug>|--all` rebuilds the search documents from the tables after text
was changed outside the app; archives, restores and switches need no reindex (ADR 0013).

## Checking the console

On your stack, against the sandbox (`bin/dockctl dev seed`): `workspaces show sandbox`,
`members list sandbox`, a token made on the Tokens page in `tokens list sandbox`, revoked with
`tokens revoke sandbox <prefix> --by dev.admin@workdock.test --ticket TEST-1`, then
`activity --ops sandbox`. `tools/dockctl/test/console.test.mjs` covers the console's argument
reading and its write rule without a database.

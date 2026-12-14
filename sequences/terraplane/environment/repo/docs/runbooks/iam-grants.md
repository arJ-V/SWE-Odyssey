# Runbook: reviewing IAM grants

Last reviewed: 2026-11

Roles are made with `modules/role/v2.0`: a trust list of AWS service principals and one inline policy
per entry of `policies` (ADR 0018). The gate refuses `*` or `<service>:*` on `*` (`IAM-001`) and
`iam:PassRole` on anything but named roles of the stack's environment (`IAM-002`, `IAM-003`). Everything
else about a grant is the reviewer's job. These are the rules reviewers apply.

## Rules

1. **Each role is one job.** A new job gets a new role named for the job (`importer`, `scorer`), never a
   share of an existing role. A role whose job is retired leaves in the same change.
2. **Actions are listed, one by one, and match what the job does.** Read actions for a job that reads,
   write actions where it writes, delete actions only where it deletes. `GetItem` and `Query` are not
   followed by `Scan` "for later". A wildcard in an action name (`dynamodb:Get*`) is refused in review
   even where the gate allows it.
3. **Resources are named.** ARNs come from module outputs in the stack or from another stack's outputs
   through `modules/remote/v1.0` (ADR 0014). A prefix of a bucket's objects is a named resource
   (`<arn>/receipts/*`); a pattern over resource names is not. A literal ARN in a stack is refused: it
   names an environment and an account that the code cannot check.
4. **Cross-service grants live in the reader's stack** and read the owner's outputs. The owner's team
   reviews them, and the reader is added to the owner's service page (`docs/services/`). The owner's
   stack never names another service's role.
5. **No grant crosses environments.** A dev role granted a prod object, or the reverse, is an incident
   (`docs/runbooks/incident-response.md`), even when it was "only to read". Reads name `${var.env}`.
6. **Passing a role names it.** `iam:PassRole` is granted on one role's ARN, the role the job passes,
   of the same environment. If the passer's module can add `iam:PassedToService`, it does.
7. **Trust names services, never principals of people or other accounts.** House roles are assumed by
   AWS services only.
8. **A policy's name is part of its address.** Renaming an inline policy (`policies = { main = ... }` to
   `{ exports = ... }`) deletes `aws_iam_role_policy.this["main"]` and creates another: in prod the
   delete needs a waiver (ADR 0003), and between the two the role lacks the policy for a moment. Rename
   only with a reason, and never during a release that depends on the old name
   (`docs/postmortems/2025-08-27-waiver-expired-mid-release.md`).
9. **Grants keep working across a change to what they name.** When a grant's resource moves (another
   stack, another module version, another output), the role keeps exactly the access it had, on the same
   object, after the last apply of the change (ADR 0014). A change that would leave a role without
   access it uses today is not merged until the role's owner agrees.
10. **The service page's access table is updated in the same change.** One row per role, action group
    and resource, inside and outside the stack.

## Reading a role's grants

```sh
bin/planectl tf <env>/<service> -- state show 'module.<role>.aws_iam_role_policy.this["<policy>"]'
grep -rn '<output name>' stacks/<env>/                # who builds grants from an output
bin/planectl graph --readers <env>/<service>          # every stack that reads this one's outputs
```

What the stack's state holds is what this repository granted. A review is about that: the code in the
diff and the plan it produces.

## Refused in review, though the gate passes them

- `s3:*` on a bucket's objects, `dynamodb:*` on one table: a service wildcard on a named resource.
- A role granted another service's role (`sts:AssumeRole` on it).
- A grant on a resource "for the next release": grants arrive with the job that uses them.
- A second role with the same trust and the same policies as an existing one.

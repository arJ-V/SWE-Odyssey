# Roles and permissions

Roles, highest first: `owner`, `admin`, `member`, `guest` (`packages/shared/src/roles.ts`). A
person has one role per workspace.

| Permission | Who | Used by |
|---|---|---|
| `workspace.read`, `projects.read`, `members.read` | everyone | reading |
| `macros.use` | everyone | macros |
| `projects.rename`, `tasks.write`, `tasks.export`, `labels.manage` | owner, admin, member | day-to-day work |
| `activity.read` | owner, admin, member | the activity log |
| `projects.archive`, `labels.purge`, `workspace.export`, `members.manage`, `settings.manage` | owner, admin | workspace management |

The map in `packages/shared/src/permissions.ts` is the source; this table is for reading.

## Adding a permission

Add it to the map with the roles that hold it, then name it in routes (`config.permission`) and
manifests. Do not test roles by name anywhere else (ADR 0003).

## Changing someone's role

Owners and admins change roles on the Members page or with
`PATCH /api/w/:ws/members/:userId {"role": ...}`; nobody can give a role above their own or change
someone above them. In workspaces linked to a directory group, the directory sync (part of SSO,
outside this repository) also sets roles: it writes `memberships` itself.

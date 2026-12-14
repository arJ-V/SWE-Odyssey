# ADR 0005: Tenancy, and data access by ownership

Status: accepted

## Decision

- Every tenant table has `workspace_id`. Database access (`pg`) lives in
  `packages/api/src/repos/` and `packages/api/src/db/` only; every repository function takes a
  `TenantCtx` (`db/tenant.ts`) first and filters by its workspace.
- Each repository file declares the tables and views it owns in a header comment
  (`// owns: projects, project_summaries`) and touches nothing else.
- Work that spans owners belongs to the command that orchestrates it, not to a repository. The
  core archive command is the example: it applies the workspace's archiving rule, then archives
  through the projects repository.

## Consequences

Rules `H3-tenant-scope` and `H3-repositories` in `dockctl verify`.

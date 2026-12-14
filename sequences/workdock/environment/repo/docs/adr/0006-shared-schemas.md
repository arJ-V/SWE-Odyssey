# ADR 0006: One schema per entity and body, in the shared package

Status: accepted

## Decision

`packages/shared/src/schemas/` holds one TypeBox schema per API entity and request body. Routes use
them for validation and for serialization (`schema.body`, `schema.response`); command handlers for
`args` and `result`; the client imports their static types. A new entity gets its schema there
first.

Errors are `AppError(code, status, extra)` from `packages/shared/src/errors.ts`, which the API
answers as `{"error": code, ...extra}`; request bodies that do not match their schema are 400
`invalid`.

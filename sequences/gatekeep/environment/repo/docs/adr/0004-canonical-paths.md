# ADR 0004: Canonical paths

Status: accepted (2024-05)

## Context

Routing, the tenant check, limits and policy all match on the request path. The upstreams, like
most application servers, decode the path and resolve dot segments themselves. If the gateway
decides on one spelling of a path and the upstream acts on another, every rule keyed on paths can
be walked around: `/t/a/orders/..%2F..%2Ft-b/orders/9` is, to an upstream, `/t/t-b/orders/9`.

## Decision

Every request is handled as the **canonical form** of its path, and the upstream receives exactly
that path (with the query string as the client sent it).

| Input | Canonical form |
|---|---|
| `%XX` of an unreserved character (`A-Z a-z 0-9 - . _ ~`) | decoded (`%41` is `A`) |
| other `%XX` | kept, upper-case hex (`%20` stays `%20`) |
| `%2F` (encoded `/`), `%5C` (`\`), `%00` | refused: 400 `path_not_canonical`; except that on a route with `encoded_slash = "pass"` a `%2F` inside a segment is kept, encoded, as part of the segment |
| on a route with `encoded_slash = "pass"`, a segment whose decoded form has a `.` or `..` component between `/` | refused |
| an encoded dot segment (`%2e`, `%2e%2e`, `.%2e`) | refused |
| repeated `/` | collapsed |
| `.` and `..` segments | resolved; `..` above the root is refused |
| a trailing `/`; letter case | kept |

A refused path never reaches an upstream.

`encoded_slash = "pass"` exists for routes whose upstream takes names that contain `/` inside one
segment and decodes the name itself; the legacy report routes are one (`Q3%2F2026`). Because that
upstream decodes the segment, a segment that would decode into a dot component is refused there
too: `..%2Fx` on a pass route is a traversal as surely as `../x` anywhere.

## Consequences

- Routes are matched on the canonical form: `/t/a/files/x/../bulk/export` is a bulk export.

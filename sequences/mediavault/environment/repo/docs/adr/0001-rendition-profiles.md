# ADR 0001: rendition kinds are declared by profiles

Status: accepted

## Context

Renditions used to be wired in by hand: a branch in the render function, a column in the
catalog, a content type in the delivery function. Each new kind touched four places and two of
them were usually forgotten.

## Decision

A rendition kind exists because there is a file `profiles/<kind>.yaml`. The profile declares

- `handler`: the function in the render function's `handlers.py` that produces the bytes,
- `catalog_field`: the attribute of the asset record that holds the rendition's key,
- `content_type`: the type the rendition is delivered with,
- `retention`: its retention class,

plus `applies_to`, `filename` and optional `bucket` and `params` (docs/renditions.md). The
pipeline works from the profiles: the probe selects the profiles that apply to an asset's media
type, the render function looks the handler up by name, and views list the renditions whose
catalog field is set. Code never branches on a kind's name.

Profiles are packaged into every function. Functions have no YAML library, so a profile keeps
to what `common/profiles.py` reads: one `key: value` per line, with plain or quoted scalars,
inline lists and inline maps.

A kind that is taken out of service is listed under `retired:` in `profiles/retired.yaml`. A
retired kind never comes back under the same name.

## Enforcement

`mvctl verify`, rule `H1-profiles`: a profile without one of the four declarations, a profile
whose handler does not exist, a profile that the functions would read differently from a YAML
parser, a `render_*` handler that no profile names, and any mention of a retired kind in code,
deploy modules, policies or the machine definition.

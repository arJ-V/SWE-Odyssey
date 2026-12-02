# ADR 0002: one key grammar for every object

Status: accepted

## Context

Keys were once built wherever an object was written. Tenants ended up with three layouts, a
tenant's data could not be found with one prefix, and a file name with a slash in it created a
"directory".

## Decision

Every object in every bucket lives at

```
tenants/<tenant>/assets/<asset_id>/<kind>/<file>
```

where `<kind>` is `original` or a rendition kind. `<file>` is chosen by the system: a fixed name
per kind, taken from the profile for renditions. Nothing a client typed is part of a key. The
client's file name is kept as data: on the object as the user metadata entry `original-name`
(percent-encoded UTF-8, because object metadata must be ASCII) and on the catalog record as
`original_name`.

Keys are built and taken apart only in `common/keys.py`. Other code calls it; it does not
format, split or match keys itself.

## Enforcement

`mvctl verify`, rule `H2-keys`: a string outside `common/keys.py` that spells out a key, and an
expression that assembles one from parts.

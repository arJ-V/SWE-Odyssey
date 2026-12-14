"""featurely: the feature store of the ML teams.

Upstream services land event batches in the landing area (featurely.landing, docs/landing.md);
the offline materializer (featurely.offline) loads them into DuckDB and computes one run per UTC
day for every published batch feature version; the online serializer (featurely.online) writes the
run in force into Redis; the streaming consumer (featurely.stream) keeps short-window counters fresh;
the serving SDK (featurely.sdk) reads them back. docs/architecture.md has the whole picture.

The command line, `bin/featctl`, belongs to the platform team and is not part of this package
(ADR 0001).
"""

__all__ = ["config", "clock", "registry", "policy", "errors"]

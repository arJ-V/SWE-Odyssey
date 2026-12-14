"""`featctl inspect ENTITY [--view V] [--raw]`: the keys of one entity and what they hold."""

from __future__ import annotations

from featurely import clock, registry
from featurely.errors import UsageError
from featurely.online import codec, keys


def inspect(cfg, entity_id: str, view: str | None = None, raw: bool = False) -> list[str]:
    reg = registry.load(cfg.repo)
    if view and view not in reg.views:
        raise UsageError(f"unknown view {view!r}; views: {', '.join(sorted(reg.views))}")
    r = cfg.redis()
    out = []
    for name in [view] if view else sorted(reg.views):
        for key in (keys.online_key(name, entity_id), keys.bucket_key(name, entity_id)):
            fields = r.hgetall(key)
            if not fields:
                continue
            ttl = r.ttl(key)
            out.append(f"{key}  ({len(fields)} field(s), expires in {ttl}s)")
            for field in sorted(fields):
                value = fields[field]
                name_ = field.decode()
                if raw:
                    shown = value.hex(" ") if not value.isdigit() else value.decode()
                elif keys.parse_counter_field(name_):
                    shown = int(value)
                else:
                    shown = codec.decode(value)
                    if name_ == keys.CUTOFF_FIELD and isinstance(shown, int):
                        shown = f"{shown} ({clock.iso(clock.from_ms(shown))})"
                out.append(f"  {name_:40} {shown}")
    if not out:
        out.append(f"no keys for {entity_id!r}" + (f" in view {view}" if view else ""))
    return out

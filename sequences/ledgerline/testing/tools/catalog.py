#!/usr/bin/env python3
"""Regenerate contracts/events/catalog.yaml of a tree from its schema files (current = newest)."""
import hashlib, pathlib, re, sys
root = pathlib.Path(sys.argv[1]) / "contracts" / "events"
order = ["EntryPosted", "RefundPosted", "SettlementCompleted", "PayoutSent"]
names = sorted((p.name for p in root.iterdir() if p.is_dir()), key=lambda n: (order.index(n) if n in order else 99, n))
lines = ["# The event catalog (docs/adr/0004-event-catalog.md): every detail-type published to ledger-bus.",
         "# current    the version producers publish",
         "# versions   every published version with the SHA-256 of its schema file; a published schema",
         "#            is frozen, so a change is a new version file and a new line here",
         "events:"]
for name in names:
    versions = sorted(int(m.group(1)) for p in (root / name).iterdir() if (m := re.fullmatch(r"v(\d+)\.json", p.name)))
    lines += [f"  {name}:", f"    current: {versions[-1]}", "    versions:"]
    lines += [f'      {v}: {{sha256: "{hashlib.sha256((root / name / f"v{v}.json").read_bytes()).hexdigest()}"}}' for v in versions]
(root / "catalog.yaml").write_text("\n".join(lines) + "\n")

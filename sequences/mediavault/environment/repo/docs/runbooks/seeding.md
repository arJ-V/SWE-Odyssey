# Seed data

A new environment gets the seed library on its first deploy: the `seed` component deploys
`mv-seed` and invokes it. The library is defined in `services/seed/plan.py`: three tenants
(`t-aurora`, `t-borealis`, `t-cascade`), 120 finished assets with their renditions, and a
group of recorded newsroom interviews with long transcripts that are still in `rendering`.

The seeder writes records and objects directly, as an import would, and gives every finished
asset each rendition that currently applies to its media type. It runs once: when the seed
tenants exist it changes nothing, so `python3 tools/seed.py` is safe to repeat.

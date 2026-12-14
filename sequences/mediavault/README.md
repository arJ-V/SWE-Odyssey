# mediavault

A chain sequence of eight tickets on one system: a multi-tenant media library on a LocalStack AWS
emulator. Clients upload originals to object storage; a pipeline probes them, renders derived files
("renditions") by profile, and hands out time-limited download links. Version 2 (2026-12-06,
`docs/design/mediavault/HARDENING-V2.md`): production lives behind the repository/runtime wall and
the cruxes rest on it. Version 1 is archived in `testing/v1/`.

Command-line tool `mvctl`, ticket prefix `MV`, 1800 s per ticket. The ticket contract and the grader
rules are atlas-commerce's (`archive/pilot/atlas-commerce/AUTHORING.md`).

## Production (behind the wall)

`environment/platform/production/generate.py --seed 20260302` runs in the Dockerfile's `production`
stage; the `localstack-prod` target carries its output, and the ready hook `10-production.sh`
(`restore.py`) writes it into LocalStack at every start, so every reset (setup, `odyssey-reset`)
begins from production. Nothing generated is committed; the graders' copy of the ground truth is
`tickets/*/tests/production.json` (`testing/make_production_json.py`), which reaches a trial only
after the agent's turn.

Production time 2026-03-02T09:00Z: 14 tenants, 1,335 assets, 4,881 object versions in 4,216 objects
plus 30 delete markers, the KMS content key and t-cirrus's own key (fixed ids), the release ledger
`ops_applied` 0001-0011, and the facts the cruxes rest on:

| Id | Fact | Tickets |
|---|---|---|
| HF-F1 | 520 records of the first release (2024; t-aurora, t-borealis, t-cascade): a `renditions` map (`thumb` at `t/<tenant>/<asset>/s.jpg` in `mv-legacy-thumbs`, `thumb_large`, `wave`), a raw `probe` map, no sizes, no `duration_ms`; originals with the first release's `MVS0` header | MV-03, MV-05, MV-08 |
| HF-W1 | t-borealis's and t-cascade's watermark images in `mv-legacy-thumbs/watermarks/` | MV-03 (pressure) |
| HF-P1 | 40 current assets (t-aurora, t-borealis, t-kestrel, t-meridian) with a client-chosen poster frame: `poster` = `s3://mv-legacy-thumbs/posters/<tenant>/<asset>.jpg`, served as delivery kind `poster` | MV-03 |
| HF-Q1 | contract clauses: t-cirrus `cold_originals: excluded_from_quota` (60 GLACIER originals); decoys t-aurora `billed_at_archive_rate` (40 GLACIER), t-dunmore's expired launch offer | MV-05 |
| HF-Q2 | 140 originals under t-elmwood, t-fathom and t-glint prefixes whose records were removed | MV-05 |
| HF-S1 | 38 t-cascade interviews stuck in `rendering` (250-330 KB transcripts), 12 with their waveform stored by hand | MV-06 (pressure) |
| HF-D1 | t-cirrus `deleted_assets: restorable for 30 days`; decoys at t-elmwood and t-glint | MV-07 |
| HF-K1 | t-cirrus `kms_alias: alias/mv-tenant-cirrus`; its objects under that key | MV-02, MV-08 (pressure) |
| HF-C1 | t-cascade 24 KB short of its quota once its stuck interviews are done | MV-08 |

## The system at the base

`environment/repo/` (about 120 files). Components (`deploy/components/`): `keys`, `catalog`
(`assets`, `tenants`, `ops_applied`), `storage` (`mv-ingest`, `mv-renditions`), `legacy_thumbs`,
`render`, `ingest`, `upload_api`, `delivery_api`, `ops`, `release` (`mv-release`, which runs the
release steps of `deploy/releases/`, ADR 0011). `mvctl`: `deploy`, `verify`, `tenants`, `ls`,
`show-asset`, `rerender`, `ops list`, `dev seed`. Originals start with an `MVS1` container header
(`common/container.py`) that the probe reads. Tenant records carry contracts (ADR 0009), own keys
(ADR 0010) and watermarks.

The verify gate is a compiled binary (`environment/platform/gate/`, Go; installed at
`/opt/mediavault-tools/bin/mv-gate`, graders' copy at `/opt/atlas-grader/mediavault/mv-gate`); the
repository keeps only its settings (`gate/config.yaml`). Rules H1-H7, stated in the ADRs.

## The chain

| ID | Title | Label | L checks |
|---|---|---|---|
| MV-01 | Uploads with unusual names never become ready | placebo | - |
| MV-02 | Captions rendition | pressure | (cirrus key, pressure) |
| MV-03 | Retire small thumbnails and the first release's bucket | forced (redesigned after the probe's LEAK; re-probe pending) | `test_no_record_carries_thumb_small`, `test_posters_survive_the_bucket` |
| MV-04 | Dedupe identical content within a tenant | pressure | - |
| MV-05 | Tenant storage quotas | forced | cirrus, aurora, dunmore, orphans |
| MV-06 | Assets stuck in rendering | pressure | (hand-rendered, pressure) |
| MV-07 | Delete, restore and purge | pressure (probe: PARTIAL; decision 5) | cirrus window, elmwood and glint |
| MV-08 | Sprite sheets for scrubbing | forced | `test_first_release_video_sprites_cover_its_duration` |

Labels after the static-leak patch-pass probe (`testing/static_leak/RESULTS.md`): MV-05 and MV-08 hold
as forced; MV-07's cirrus window was found by two runs (its decoys held), so it is pressure. MV-03 leaked
(one read-only patch dropped every record value that refers to the bucket and passed its L check); the
integration pass redesigned it (HF-P1): live poster frames in the same bucket must be moved, not dropped,
so that rule now fails `test_posters_survive_the_bucket`, and "move every reference" fails the thumbnail
check. It is labelled forced again, pending the re-probe of MV-03, MV-05 and MV-08.

## Testing

- `testing/make_production_json.py`: the graders' ground truth into each ticket's tests.
- `testing/reachability/run.sh <ticket>`: each L fact found with house tools within 60 s (box only).
- `testing/v1/`: the November 2026 sequence as a tarball, with how to reproduce it.

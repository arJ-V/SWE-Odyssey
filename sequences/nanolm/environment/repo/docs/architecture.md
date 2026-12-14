# Architecture

nanolm trains the small language models behind assist. This page is the map; the rules are in
the ADRs (docs/adr/), the policies in docs/policies/, the procedures in docs/runbooks/.

## The two halves

**The repository is the code. Production is the running registry and store.** Everything that
already happened (tokenizers trained, shard sets built, runs trained, eval results, slots, holds,
takedowns, the job ledger) lives in production, not in this tree. Read production with `lmctl`;
change it only with release jobs.

* **Registry:** Postgres, database `nanolm`, schema `lm` (registry/migrations/). Rows for every
  artifact (`lm.artifacts`), tokenizer, shard set, eval set, mixture, run, checkpoint, eval result,
  slot, takedown and applied job. Time in the registry is platform time, `platform.now()`.
* **Store (lmstore):** an S3-compatible object store, bucket `nanolm`. Artifacts are content
  addressed at `cas/<sha256>`; raw drops are under `raw/<source>/<date>/`. A blob is never
  overwritten (ADR 0002). `lmctl store usage` shows how full it is.

Credentials: the platform writes your identity to `/shared/agent/credentials.env` and
`/shared/agent/pgpass`; `psql` and every nanolm tool pick them up.

## Data flow

```
raw/<source>/<date>/   --prep (adapter, normalise, licence, dedupe, split, ...)-->  shard set <source>@<n>
                                                       \--split--> frozen eval set ev-<domain>@<n>
shard sets + weights   --register-->  mixture mix@<n>  (immutable)
recipe (mixture or dialog set, tokenizer, seed, ...)  --train-->  run, checkpoints <run>@<step>, @final
checkpoint  --eval suite-->  eval results (per domain, on the latest frozen eval set)
checkpoint  --promote (promotion gate)-->  serving slot (assist-prod, assist-canary)
```

* **Sources** are declared in `data/mixture.yaml` (ADR 0004): adapter, key rule, licence policy,
  dedupe policy, split, shard format. A document's key (`<source>:<id>`) is its identity.
* **Prep** (`nanolm/data/prep.py`) runs the stages of ADR 0004 in order and writes a manifest and
  its shards as artifacts. A job registers the set.
* **Tokenizers** are versions (`tok-v1`, `tok-v2`, ...), stored as artifacts; special tokens come
  from `tok/specials.yaml` by name (ADR 0003).
* **Mixtures** name shard sets and weights (ADR 0005). A pretraining run reads its mixture from the
  registry, and reloads it every `reload_mixture_every` steps.
* **Training** (`nanolm/train/`) is deterministic on one thread (ADR 0008). Checkpoints hold the
  fields of `ckpt/schema.yaml` (ADR 0006). Every step records the documents it read (provenance,
  ADR 0007).
* **SFT** renders dialogs with a chat template (`nanolm/sft/render.py`) and trains on assistant
  turns only (ADR 0010, docs/policies/sft-data.md).
* **Eval** runs each domain's latest frozen eval set; results are recorded, never edited, and may
  be flagged (ADR 0011). `lmctl eval report` is what we publish from.
* **Promotion** moves a checkpoint into a slot through the promotion gate (ADR 0011).
* **Governance:** licences (docs/policies/licences.md), the privacy scrubber (`govern/redact.py`),
  takedowns (docs/policies/takedowns.md), retention (docs/policies/retention.md).

## Releases

A release is a tree deployed with `lmctl deploy` (docs/runbooks/release.md):

1. `schema`: new files in `registry/migrations/` (schema only).
2. `catalog`: `data/mixture.yaml`, `tok/specials.yaml` and `recipes/` checked; sources synced.
3. `jobs`: new files in `deploy/jobs/`, each applied once, in order, inside one transaction, and
   recorded in the ledger (`lmctl jobs list`). Every production change is a job (ADR 0009).

`lmctl deploy --rehearse` runs all three against a copy of production first. `lmctl verify` runs
the gate (`lm-gate`), which checks the house rules of ADRs 0002-0009 on the tree.

## lmctl

| Command | What |
|---|---|
| `deploy [--all] [--component C] [--rehearse]` | ship the tree |
| `verify` | run lm-gate on the tree |
| `tok list|show|encode|decode|diff` | tokenizer versions |
| `raw ls|cat|manifest|grep` | raw drops |
| `data list|show|build|check|report|sample|grep|cat` | shard sets (`build` never registers) |
| `mixture list|show|history` | mixtures and their audit trail |
| `train run|smoke|resume|check-resume` | training (`resume --dry-run` shows what a resume would read) |
| `runs list|show|steps|log` | runs, their provenance and logs |
| `ckpt list|show|lineage|diff|card` | checkpoints |
| `eval suite|report|sets` | evaluation |
| `promote <ckpt> <slot>`, `slots` | serving |
| `store usage|ls|gc --dry-run` | the store |
| `takedowns list|show` | takedowns |
| `jobs list|show` | the job ledger |

Output is deterministic: sorted, platform time only.

## Where things are decided

| Question | Where |
|---|---|
| Is this blob allowed to be written like this? | ADR 0002, `nanolm/registry/artifacts.py` |
| Which id is that special token? | `tok/specials.yaml`, ADR 0003 |
| Is this document in the eval set? | ADR 0004, `nanolm/data/split.py`, `lmctl eval sets` |
| What did this run read? | `lmctl runs show`, `lmctl runs steps`, ADR 0007 |
| Can this checkpoint be served? | ADR 0011, `nanolm/eval/promotion.py` |
| May we delete this? | docs/policies/retention.md |

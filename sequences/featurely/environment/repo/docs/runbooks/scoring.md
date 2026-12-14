# Runbook: scoring jobs

The scoring framework (ADR 0011) runs batch models from `models/`: a job (`models/jobs.yaml`) puts a
model and an input spec (`models/specs/`) together for a consumer declared in
`registry/consumers.yaml`. Everything below runs from the repository root with the house clock and
`$FEATURELY_HOME` of the sandbox (README).

## What runs every night

```
bin/featctl schedule list            # basket-score 01:10Z, refund-watch 01:15Z, care-card 01:20Z
bin/featctl score list               # jobs, specs and models
bin/featctl score show refund-watch  # the job's model, spec, inputs and transforms
```

| Job | Model | Spec | Writes | Owner |
|---|---|---|---|---|
| `basket-propensity` | `basket_propensity_v1` (scorecard) | `basket_propensity` (profiles) | `scores/basket_propensity/<YYYYMMDD>.jsonl` | Growth ML |
| `refund-watch` | `rules/refund_watch` (rule pack) | `refund_watch` (profiles) | `scores/refund_watch/<YYYYMMDD>.jsonl` | Risk |

Customer care's account card (`bin/featctl run care_card --date D`, docs/runbooks/care-card.md) is a
consumer on the framework's specs and rule packs rather than a job.

Every job runs after `online-daily`: it scores what the online store serves when it runs. A job run
before the online store has the night's runs scores yesterday's values; rerun it.

## Rerunning a night

```
bin/featctl score run basket-propensity --date 2026-03-02
bin/featctl score show basket-propensity --date 2026-03-02     # the manifest: rows, hashes, summary
```

A run replaces the day's file whole (it writes a temporary file and renames it), so readers never
see half a night. The manifest beside it (`<file>.manifest.json`) records the model's file hash, the
spec's hash, the source's counts (profiles, accounts, members folded) and score quantiles.

## Why did a score move?

1. `bin/featctl score show JOB --date D` for both days: did the model or the spec hash change?
2. `bin/featctl score diff $FEATURELY_HOME/scores/<job>/<day1>.jsonl $FEATURELY_HOME/scores/<job>/<day2>.jsonl`:
   who was added, who left, who moved most.
3. `bin/featctl score explain JOB --date D --id ID`: the values the model was given before and after
   their transforms, and its account of the score (contributions for a logistic model, points for a
   scorecard, rules for a pack). For an accounts spec, `--id` is the owner's, and the output lists
   the plan's member profiles that were folded in.
4. `bin/featctl inspect ID` shows what the online store holds for one profile.

## Changing a model, a spec or a transform

1. Change the file (`models/<name>.json`, `models/specs/<name>.yaml`, `models/rules/<name>.yaml`).
2. `bin/featctl score check`: every job, spec and model loads and agrees (refs exist and are served
   online, the consumer declares them, the model's inputs are in the spec).
3. Score to a scratch file and diff it against the night's:

   ```
   bin/featctl score run basket-propensity --date 2026-03-02 --out /tmp/basket.jsonl
   bin/featctl score diff $FEATURELY_HOME/scores/basket_propensity/20260302.jsonl /tmp/basket.jsonl
   ```

   `diff` exits 1 when anything differs; `--tolerance` ignores score moves below a threshold.
4. Say in the change why every difference is meant. A new model version is a new file (`_v2`), not
   an edit of the live one: the manifests of past nights name the old file's hash.

A spec that reads a new feature version needs that ref declared for the job's consumer in
`registry/consumers.yaml` first (docs/consumers.md); `score check` names what is missing.

## Changing a rule pack

Risk's and customer care's rule packs are theirs: changes go through the owning team's review.
A rule's `action` is one of the pack's `actions`, listed least severe first; a row takes the most
severe action among the rules that fire, else the pack's `default`. `score explain` shows every
rule, whether it fired and its conditions.

## When a job fails

| Message | Meaning |
|---|---|
| `spec X reads R, not declared for C` | the consumer's declaration lacks a ref the spec reads |
| `model M takes I, which spec S does not give` | the model and the spec disagree about inputs |
| `input I: missing value` | a version served a missing value; specs read versions with a zero or constant policy only |
| `no <file> for <day>; the job that writes it runs first` | a csv spec's file is not there for the day |
| `R is not served online` | the spec reads a version that is not published online (`featctl registry list`) |

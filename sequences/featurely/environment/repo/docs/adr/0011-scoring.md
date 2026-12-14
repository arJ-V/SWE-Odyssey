# ADR 0011: The scoring framework

Status: accepted (2026-01)

## Context

By the end of last year three teams scored customers in batch, each its own way. Growth's churn
scorer (`consumers/churn_scorer`) reads the nightly CSV export and carries a logistic model of its
own. Risk kept its refund watchlist in a notebook that read the online store with a copy of the
v0 key format, and broke when the format changed. Customer care wanted an account card for its
support console and was about to write a fourth scorer. Growth's basket propensity scorecard was
fitted in January and had nowhere to run.

Each scorer had re-decided the same things, differently: which customers to score, how a missing
value is filled (the notebook filled with 0 where the policy says otherwise, ADR 0004), how cents
become dollars, how a family plan's profiles add up, and where the night's output goes. None of
them recorded what a night's scores were computed from, so "the scores moved on Tuesday" took a
day to explain.

## Decision

Batch scoring runs on one framework, `featurely/scoring/`, with its configuration as data in
`models/`.

- **A model is a file.** Logistic models and scorecards are JSON (`models/<name>.json`), rule
  packs are YAML (`models/rules/<name>.yaml`). The framework evaluates three kinds and no others:
  `logistic`, `scorecard`, `rule_pack` (`featurely/scoring/models.py`). A model names its inputs.
- **An input spec says what a model is given** (`models/specs/<name>.yaml`): a source, a
  population and one entry per input with its transform.
  - Source `sdk` reads feature versions through `FeatureClient.get`, filled by each version's
    policy. The framework never reads unfilled values and never fills a value itself (ADR 0004).
    A spec may not read a version whose policy is `null`: models take no missing inputs.
  - Source `csv` reads a file another job wrote under `$FEATURELY_HOME`, for consumers that
    score what a job already computed.
  - The population is the entities with values in the spec's views, less excluded id kinds
    (test accounts always).
  - `population.accounts: true` makes one row per account, by `featurely.entities` (ADR 0012):
    the accounts as known at the house clock, never the owner a member id names. Each input
    then names its fold rule (`sum`, `owner`, `max`, `min`, `any`). There is no default rule:
    a count adds up across a plan, an average does not, and a wrong default is silent.
- **Transforms are named, parsed and hashed** (`featurely/scoring/transforms.py`): `dollars`,
  `cap:N`, `flag`, `bucket:...` and the others. A spec's hash covers its source, population,
  inputs, folds and the canonical spelling of each transform.
- **A job is a model, a spec and a consumer** (`models/jobs.yaml`). The consumer is declared in
  `registry/consumers.yaml` like any other, and a job refuses to run when its spec reads a ref the
  consumer does not declare, or when the model takes an input the spec does not give. A job writes
  one JSON line per row, sorted by id, whole or not at all, and a manifest beside it with the model's
  and the spec's hashes, the source's counts and a summary of the scores.
- **`bin/featctl score`** (a plugin, `deploy/commands.yaml`) lists, shows, runs, explains, diffs and
  checks jobs. Scheduled jobs run `score run JOB --date {date}` (`deploy/schedule.yaml`).
- Consumers that present something other than a score (customer care's account card) use the
  framework's specs, sources and rule packs directly and keep their own output.

## Consequences

- A model or spec change is reviewed with `score run JOB --date D --out FILE` and
  `score diff` against the night's file (docs/runbooks/scoring.md). Every difference is explained
  in the change.
- The basket propensity scorecard and Risk's refund watchlist run as jobs; the account card reads
  its rows through an input spec.
- The churn scorer predates the framework and still scores the export's rows with its own model
  code (`consumers/churn_scorer/model.py`); the framework's logistic model gives the same float for
  the same row (`tests/test_scoring_models.py`). Moving it onto a job is the natural next step once
  it no longer reads the export.
- The framework scores what the online store serves now; it is not a way to score the past.
  Scoring as of an earlier moment is a training set's job (ADR 0010).

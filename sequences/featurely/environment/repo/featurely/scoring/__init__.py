"""The scoring framework (ADR 0011): models scored in batch from input specs, through the SDK.

    from featurely import scoring

    spec = scoring.spec.load(cfg.repo, "basket_propensity")      # models/specs/basket_propensity.yaml
    frame = scoring.sources.read(cfg, spec, day)                 # {id: {input: model input}}
    model = scoring.models.load(cfg.repo, "basket_propensity_v1")
    model.score(frame.rows["c_000123"])

    scoring.jobs.run(cfg, "basket-propensity", day)              # a declared job (models/jobs.yaml)

A model is a file in `models/` (logistic models and scorecards as JSON, rule packs as YAML in
`models/rules/`); an input spec says where each of its inputs comes from (a feature version through
the SDK, or a column of a file a job wrote) and how it is transformed; a job puts the two together
for a consumer declared in registry/consumers.yaml and writes the night's rows under
$FEATURELY_HOME. Specs that present accounts fold member profiles into their owner's row with
featurely.entities (ADR 0012), one rule per input.

`featctl score` (featurely/scoring/cli.py) lists, shows, runs, explains, diffs and checks them;
docs/runbooks/scoring.md says when to use which.
"""

from featurely.scoring import compare, jobs, models, sources, spec, transforms

__all__ = ["compare", "jobs", "models", "sources", "spec", "transforms"]

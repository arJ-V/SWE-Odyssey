# ADR 0005: Mixtures are registered and immutable

Status: accepted (2025-09)

## Decision

* A mixture (`mix@<n>`) names shard sets and their weights. It is registered by a job
  (`register_mixture`) and **never changes**: a change is a new mixture. The registry enforces it:
  trigger `mixtures_immutable` (migration 0011) refuses UPDATE and DELETE on `lm.mixtures`, and
  `mixtures_audit` records any change that gets past it in `lm.registry_audit`.
* Recipes name a mixture; `lmctl mixture show` prints its weights; `lmctl mixture history` prints
  its audit trail.
* The sampler (`nanolm.data.sampler`) draws each row's set from the weights with integer draws
  keyed by `(seed, step)` (ADR 0008). A set with weight 0 is never drawn.
* A new mixture that "keeps the other sources' shares" scales the current weights of the mixture it
  derives from to the remaining mass.

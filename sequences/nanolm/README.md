# nanolm

A chain sequence of eight tickets on the compose platform (docs/design/PLATFORMS.md): an ML
engineering team trains small GPT models on CPU behind an internal assistant. Design:
docs/design/nanolm/ (SEQUENCE.md, tickets/, HARDENING-V2.md).

* `environment/repo/`: the start repository (Python, PyTorch 2.5 CPU): tokenizers, data prep and
  mixtures, training, SFT, eval, the registry client, release jobs, governance, `bin/lmctl`, docs.
* `environment/gate/`: `lm-gate`, the house-rule gate (`lmctl verify`).
* `environment/platform/`: the services. `registry` (Postgres 16.4) and `lmstore` (the platform's
  blob store) restore production at every reset; `production/` generates it in the image's
  `production` stage (build.sh, build.py, corpus.py) and `facts.json` is what graders know about it.
  `credentials` is the controller's identity hook (builder and verifier).
* `tickets/NL-0N/`: ticket.md (the request), ticket.toml (grading, L checks, known-bads), hints.md,
  gold.patch (cumulative reference), known_bad/, tests/.
* `testing/`: the grader library (nl_lib.py), sync_helpers.sh, regen_facts.sh, reachability probes,
  trace_metrics.yaml.

Regenerating production: `testing/regen_facts.sh` (then re-validate every ticket).

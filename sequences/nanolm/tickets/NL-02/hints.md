- A source is declared in `data/mixture.yaml` (ADR 0004) and read by an adapter in
  `nanolm/data/adapters/`. A snapshot drop's manifest names the other files it carries.
- Licence policies are in `docs/policies/licences.md`: a source whose items carry their own
  licence uses `train-ok`.
- Near-duplicate removal runs inside the source's train split only (ADR 0004, stage 6).
- Eval sets are frozen by a job (op `freeze_eval_set`) before the first train set is built.
- Mixtures are immutable registry rows; `lmctl mixture show` prints what is registered (ADR 0005).
- Eval domains are listed in `nanolm/eval/domains.py`.

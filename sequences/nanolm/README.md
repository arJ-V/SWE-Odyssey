# nanolm

**Data and training pipeline for a small in-house language model.** The repository is Python and PyTorch: data prep, mixtures (sets with sampling weights), training, SFT (fine-tuning), eval and the `lmctl` tool. Production is a registry and blob store holding the history: runs, notes, logs, eval results, mixture edits, holds and takedowns. Changes ship as numbered release jobs; anything done by hand in the shell is wiped at grading. Code and lessons carry forward, such as the ticket-id alias and the checkpoint format.

The environment runs in Docker; its services run under Docker Compose. The team's command-line tool is `lmctl`.

| Ticket | Title | What it asks |
|---|---|---|
| NL-01 | Chat turn tokens | Add tokenizer `tok-v3` with three turn tokens, a chat template, and an exact checkpoint upgrade |
| NL-02 | Code corpus | Add a `code` source with licence filter, dedupe, frozen eval set, and mixture `mix@9` |
| NL-03 | Placeholder leakage | Build SFT set `chat@5` so the model never learns to emit scrubber placeholders |
| NL-04 | Contaminated eval | Remove eval tickets from training, flag tainted results, add tickets back in `mix@10` |
| NL-05 | Exact resume | Make resumed runs exact and resume base-0601 on the documents it would have seen |
| NL-06 | Packed pretraining | Add a `math` source, `mix@11`, and packed sequences with per-document attention masks |
| NL-07 | Storage cleanup | Retire shard format v1 and garbage-collect the store under 60%, keeping legal holds |
| NL-08 | Takedowns stick | Resolve takedown targets properly, purge material, block tainted checkpoints from promotion |

Tickets run in this order. Each starts from the environment with the reference changes of the
earlier tickets applied and deployed. `tickets/<ID>/ticket.md` is all the agent is given; the
grader in `tickets/<ID>/tests/` runs against the live environment and is never shown to it.

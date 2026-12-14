# Licence policies

A source declares one policy in `data/mixture.yaml`; `nanolm/govern/licences.py` applies it in
prep's `licence` stage.

| Policy | Meaning |
|---|---|
| `internal` | Everything in the source was written by us or for us (wiki, tickets, faq, chat). Every document may be trained on. |
| `train-ok` | Items carry their own licence; the adapter puts it in `doc.meta["licence"]`. Only licences in `TRAINABLE` (`internal-ok`) may be trained on. Anything else, including no licence, is left out. |

A licence decision is about the item, not its name: never infer a licence from a repository or page
name. Model cards list each source with its policy (ADR 0012).

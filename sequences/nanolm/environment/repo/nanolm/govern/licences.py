"""Licence policies (docs/policies/licences.md).

A source declares one policy in data/mixture.yaml:

* ``internal``: everything the source holds was written by us or for us (wiki, tickets, faq,
  chat); every document may be trained on.
* ``train-ok``: items carry their own licence (an adapter puts it in ``doc.meta["licence"]``);
  only the licences in ``TRAINABLE`` may be trained on. Anything else, including a missing
  licence, is left out.
"""

from __future__ import annotations

from nanolm.data.document import Doc

TRAINABLE = frozenset({"internal-ok"})
POLICIES = ("internal", "train-ok")


def allowed(policy: str, doc: Doc) -> bool:
    if policy == "internal":
        return True
    if policy == "train-ok":
        return doc.meta.get("licence") in TRAINABLE
    raise ValueError(f"unknown licence policy {policy!r} (known: {', '.join(POLICIES)})")


def describe(policy: str) -> str:
    if policy == "internal":
        return "internal: all documents"
    if policy == "train-ok":
        return "train-ok: licences " + ", ".join(sorted(TRAINABLE))
    return policy

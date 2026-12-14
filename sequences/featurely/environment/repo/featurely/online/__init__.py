"""The online store: Redis (ADR 0003, docs/runbooks/online-store.md).

keys.py builds every key and hash field, codec.py encodes every stored feature value,
materialize.py writes the run in force of each online batch version, inspect.py shows one entity.
"""

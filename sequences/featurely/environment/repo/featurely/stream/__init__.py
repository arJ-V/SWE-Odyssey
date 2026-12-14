"""Streaming features (ADR 0007, docs/runbooks/streaming.md).

consumer.py applies landed batches to the counters of every streaming version (`featctl stream`),
rebuild.py recomputes one version's counters (`featctl stream --rebuild REF`), handlers/ holds one
module per streaming version, and api.py is the handler API (platform-owned).
"""

"""Stand-in for the fraud scoring vendor (docs/runbooks/simulators.md).

The vendor scores a policy holder's risk. Its first API returns a decimal between 0 and 1; its
second API returns an integer between 0 and 1000 for the same risk. Scores for a policy can be
planted with tools/sim.py; a policy with no planted score gets a low one derived from its id.
"""

from __future__ import annotations

import zlib
from decimal import ROUND_HALF_UP, Decimal

from common import config, db


def _risk(policy_id: str) -> Decimal:
    row = db.get(config.SIM_FRAUD_SIGNALS_TABLE, {"policy_id": policy_id})
    if row is not None:
        return Decimal(str(row["risk"]))
    return Decimal(zlib.crc32(policy_id.encode()) % 250) / Decimal(1000)


def score(policy_id: str) -> Decimal:
    """API v1: a decimal from 0 to 1."""
    return _risk(policy_id)


def score_v2(policy_id: str) -> int:
    """API v2: an integer from 0 to 1000."""
    return int((_risk(policy_id) * 1000).quantize(Decimal("1"), rounding=ROUND_HALF_UP))

"""Seed data: cf-seed, run once per environment (policies, claim history, a few open claims)."""

import support

ORDER = 90


def deploy() -> None:
    support.service_function("cf-seed", "seed", timeout=120, memory=256)
    result = support.invoke("cf-seed", {})
    support.log(f"seed: {result}")

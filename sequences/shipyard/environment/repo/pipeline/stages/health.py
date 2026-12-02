"""health: the service must answer the health check its manifest declares."""

from __future__ import annotations

from common import lambda_ops as ops


class Unhealthy(Exception):
    pass


def check(function: str, qualifier: str, payload: dict, expect: dict) -> dict:
    """Invoke the health check once; Unhealthy when the answer is not what the manifest expects."""
    answer = ops.invoke(function, payload, qualifier=qualifier)
    wrong = {key: answer.get(key) for key, value in expect.items()
             if not isinstance(answer, dict) or answer.get(key) != value}
    if wrong:
        raise Unhealthy(f"{function}:{qualifier} answered {wrong}, expected {expect}"
                        + (f" ({answer.get('problems')})" if isinstance(answer, dict) and answer.get("problems") else ""))
    return answer


def run(ctx) -> dict:
    answer = check(ctx.function, ops.LIVE, ctx.manifest.health_payload, ctx.manifest.health_expect)
    return {"checked": ops.LIVE, "config_hash": answer.get("config_hash")}


def rollback(ctx) -> None:
    """A health check changes nothing."""

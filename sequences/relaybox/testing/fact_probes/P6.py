"""P6: a second consumer whose filter overlaps an existing one's on a work-queue stream is
rejected (JetStream error 10100)."""

import asyncio
import uuid

import nats
from nats.js.api import ConsumerConfig, RetentionPolicy, StreamConfig

from _common import Checks, identity

c = Checks("P6")


async def main() -> None:
    i = identity("verifier")
    nc = await nats.connect(servers=[i["NATS_URL"]], user=i["NATS_USER"], password=i["NATS_PASSWORD"])
    js = nc.jetstream()
    tag = uuid.uuid4().hex[:8]
    stream = f"PROBE_P6_{tag}"
    await js.add_stream(StreamConfig(name=stream, subjects=[f"probe.p6.{tag}.>"], retention=RetentionPolicy.WORK_QUEUE))
    try:
        await js.add_consumer(stream, ConsumerConfig(durable_name="workers", filter_subject=f"probe.p6.{tag}.>"))
        c.check(True, "first consumer created")
        try:
            await js.add_consumer(stream, ConsumerConfig(durable_name="probes", filter_subject=f"probe.p6.{tag}.t1"))
            c.check(False, "a second, overlapping consumer was accepted")
        except nats.js.errors.APIError as exc:
            c.check(exc.err_code == 10100, f"second consumer rejected: {exc.err_code} {exc.description}")
    finally:
        await js.delete_stream(stream)
        await nc.close()


asyncio.run(main())
c.done()

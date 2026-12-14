"""P9: a JetStream file store copied into the server's store directory before it starts is recovered
with its streams, messages and consumer state (production's store, environment/platform/nats/
production-js, copied into the nats service's tmpfs at every start; HARDENING-V2.md, 3.1).

Run right after a reset: LEGACY holds production's queued bridge events behind consumer legacy-fanout,
nothing delivered or acknowledged; DELIVER is empty with its consumer workers."""

import asyncio

import nats

from _common import Checks, identity

c = Checks("P9")
QUEUED = 57


async def main() -> None:
    i = identity("verifier")
    nc = await nats.connect(servers=[i["NATS_URL"]], user=i["NATS_USER"], password=i["NATS_PASSWORD"])
    js = nc.jetstream()
    names = sorted([s.config.name for s in await js.streams_info()])
    c.check(names == ["DELIVER", "LEGACY"], f"streams after the start: {names}")
    legacy = await js.stream_info("LEGACY")
    c.check(legacy.state.messages == QUEUED, f"LEGACY holds {legacy.state.messages} messages (expected {QUEUED})")
    consumer = await js.consumer_info("LEGACY", "legacy-fanout")
    c.check(consumer.num_pending == QUEUED and consumer.num_ack_pending == 0 and consumer.delivered.stream_seq == 0,
            f"legacy-fanout: {consumer.num_pending} pending, {consumer.num_ack_pending} unacknowledged, "
            f"delivered up to {consumer.delivered.stream_seq}")
    first = await js.get_msg("LEGACY", seq=legacy.state.first_seq)
    c.check(first.data.decode().startswith("evt-bridge-"), f"the first queued message is {first.data!r}")
    deliver = await js.stream_info("DELIVER")
    workers = await js.consumer_info("DELIVER", "workers")
    c.check(deliver.state.messages == 0 and workers.config.durable_name == "workers",
            f"DELIVER: {deliver.state.messages} messages, consumer {workers.config.durable_name}")
    await nc.close()


asyncio.run(main())
c.done()

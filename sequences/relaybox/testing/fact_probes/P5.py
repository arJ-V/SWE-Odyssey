"""P5: on core NATS, each plain subscriber gets every message; a queue group splits them; a message
published while nobody subscribes is dropped."""

import asyncio
import uuid

import nats

from _common import Checks, identity

c = Checks("P5")


async def main() -> None:
    i = identity("verifier")
    nc = await nats.connect(servers=[i["NATS_URL"]], user=i["NATS_USER"], password=i["NATS_PASSWORD"])
    subject = f"relay.changes.probe_{uuid.uuid4().hex[:8]}"
    await nc.publish(subject, b"before anyone listened")
    await nc.flush()
    counts = {"plain1": 0, "plain2": 0, "queue1": 0, "queue2": 0, "early": 0}

    def counter(name):
        async def handler(msg):
            if msg.data == b"before anyone listened":
                counts["early"] += 1
            counts[name] += 1
        return handler

    await nc.subscribe(subject, cb=counter("plain1"))
    await nc.subscribe(subject, cb=counter("plain2"))
    await nc.subscribe(subject, queue="workers", cb=counter("queue1"))
    await nc.subscribe(subject, queue="workers", cb=counter("queue2"))
    await nc.flush()
    for n in range(10):
        await nc.publish(subject, f"m{n}".encode())
    await nc.flush()
    await asyncio.sleep(1)
    await nc.close()
    c.check(counts["plain1"] == 10 and counts["plain2"] == 10, f"two plain subscribers: {counts['plain1']} and {counts['plain2']} of 10")
    c.check(counts["queue1"] + counts["queue2"] == 10 and min(counts["queue1"], counts["queue2"]) > 0,
            f"a queue group of two split them {counts['queue1']} + {counts['queue2']}")
    c.check(counts["early"] == 0, "the message published before anyone subscribed was not delivered")


asyncio.run(main())
c.done()

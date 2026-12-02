"""mf-tick: periodic work, run every minute by the rule mf-tick-every-minute.

Today that is a heartbeat: the `heartbeat` item of the settings table says when the scheduler
last ran and how many times.
"""

from runtime import layers

layers.load()

from common import clients, clock, config, log  # noqa: E402


def handle(event, context):
    stamp = clock.iso()
    item = clients.table(config.SETTINGS).update_item(
        Key={"name": "heartbeat"}, UpdateExpression="SET last_tick = :t ADD ticks :one",
        ExpressionAttributeValues={":t": stamp, ":one": 1}, ReturnValues="ALL_NEW")["Attributes"]
    log.emit("tick", at=stamp, ticks=int(item["ticks"]))
    return {"at": stamp, "ticks": int(item["ticks"])}

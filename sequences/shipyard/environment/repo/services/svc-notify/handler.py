"""svc-notify: queue a customer notification.

    GET /notify?to=ada@example.test&template=order-shipped   -> the message as it would be sent
"""

from common import service

import templates


def work(params, cfg):
    template = params.get("template", "order-shipped")
    return {"from": cfg["sender"], "to": params["to"], "channel": cfg["channel"],
            "subject": templates.subject(template), "max_batch": int(cfg["max_batch"]), "queued": True}


handler = service.entrypoint(work, secrets=("smtp-password",))

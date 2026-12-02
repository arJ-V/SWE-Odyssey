"""svc-billing: the sample billing service.

Invoked with {"action": ..., "tenant": ..., ...}; `at` (optional) is when the action happened.

    pay_invoice   invoice_id, amount_minor, currency, payer_email
    refund        invoice_id, amount_minor, currency, approved_by (an email)
"""

from common import audit


def handle(event, context):
    action, tenant, at = event.get("action"), event.get("tenant"), event.get("at")
    if action == "pay_invoice":
        audit.emit("invoice.paid", tenant, at=at, invoice_id=event["invoice_id"],
                   amount_minor=int(event["amount_minor"]), currency=event["currency"],
                   payer_email=audit.pii(event["payer_email"]))
    elif action == "refund":
        # Refunds are booked by the nightly job, which only has the log path.
        audit.log("invoice.refund", tenant, at=at, invoice_id=event["invoice_id"],
                  amount_minor=int(event["amount_minor"]), currency=event["currency"],
                  approved_by=audit.pii(event["approved_by"]))
    elif action == "ping":
        return {"ok": True, "action": "ping"}
    else:
        raise ValueError(f"svc-billing: unknown action {action!r}")
    return {"ok": True, "action": action}

"""Fee previews for sales and finance (docs/runbooks/console-reports.md, "Fee preview").

Before sales changes a contracted merchant's pricing, finance wants to see what the change does:
the fee on a few typical amounts under the current terms and under the proposed ones, and what
the merchant's recent captures would have been charged. Everything here computes the fee exactly
as the poster does, through common/fees.py with the merchant's terms, and the entries through the
posting rules, so a preview cannot disagree with what will be posted. Pricing changes apply to
payments posted after them (ADR-0010): a repricing preview never changes a posted fee.
"""

from __future__ import annotations

from common import accounts, fees, money, posting_rules, terms

PRICING_FIELDS = ("fee_bps", "fee_min", "fee_cap")
# Amounts (minor units) previewed when none are given: a small, a typical and a large payment.
SAMPLE_AMOUNTS = (500, 2500, 12000, 250000)


class PreviewError(ValueError):
    pass


def proposed(current: dict, changes: dict) -> dict:
    """The terms with pricing changes applied. Only pricing fields can be previewed."""
    unknown = sorted(set(changes) - set(PRICING_FIELDS))
    if unknown:
        raise PreviewError(f"only {', '.join(PRICING_FIELDS)} can be previewed, not {', '.join(unknown)}")
    out = dict(current)
    for name, value in changes.items():
        if value is not None and (not money.is_minor(value) or value < 0):
            raise PreviewError(f"{name} must be a whole number of basis points or minor units (or null)")
        out[name] = value
    return out


def effective_bps(fee: int, gross: int) -> int:
    """The fee as basis points of the gross (rounded half to even), for comparing pricing."""
    return money.share_of(10000, fee, gross) if gross else 0


def preview_capture(gross: int, merchant_terms: dict, account_id: str | None = None) -> dict:
    """The fee, the net and the entries a capture of `gross` would get under `merchant_terms`."""
    if not money.is_minor(gross) or gross <= 0:
        raise PreviewError("the amount must be a positive whole number of minor units")
    fee = fees.fee_for(gross, merchant_terms)
    legs = posting_rules.legs("capture", {"gross": gross, "fee": fee})
    out = {"gross": gross, "fee": fee, "net": gross - fee, "effective_bps": effective_bps(fee, gross),
           "legs": [dict(leg, ledger_account=accounts.ledger_account(account_id, leg["role"]) if account_id else None)
                    for leg in legs]}
    return out


def compare(amounts, current: dict, changed: dict) -> list[dict]:
    """For each amount: the fee now, the fee under the proposed terms, and the difference."""
    after = proposed(current, changed)
    rows = []
    for gross in amounts:
        fee_now, fee_then = fees.fee_for(gross, current), fees.fee_for(gross, after)
        rows.append({"gross": gross, "fee_now": fee_now, "fee_proposed": fee_then, "difference": fee_then - fee_now,
                     "bps_now": effective_bps(fee_now, gross), "bps_proposed": effective_bps(fee_then, gross)})
    return rows


def reprice(captures: list[dict], current: dict, changed: dict) -> dict:
    """What `captures` (transactions rows of type capture) were charged, and what the proposed terms
    would have charged for the same amounts. `charged` is the fee recorded on each transaction (the
    terms of the day it was posted), so it may differ from today's terms too."""
    after = proposed(current, changed)
    charged = now = then = 0
    count = 0
    for txn in captures:
        gross = int(txn.get("amount", 0))
        if gross <= 0:
            continue
        count += 1
        charged += int(txn.get("fee", 0))
        now += fees.fee_for(gross, current)
        then += fees.fee_for(gross, after)
    return {"captures": count, "charged": charged, "under_current_terms": now, "under_proposed_terms": then,
            "difference": then - now}


def format_row(row: dict, currency: str) -> dict:
    """The same row with every amount also as a decimal string of the merchant's currency."""
    return dict(row, **{f"{name}_display": money.format_minor(row[name])
                        for name in ("gross", "fee", "net", "fee_now", "fee_proposed", "difference")
                        if name in row}, currency=currency)


def merchant_terms(merchant_id: str) -> dict:
    """The merchant's current terms, read fresh (the preview must not use a cached row)."""
    found = terms.lookup(merchant_id, fresh=True)
    if found is None:
        raise PreviewError(f"{merchant_id} has no terms: it is not onboarded")
    return found


def recent_captures(account_id: str, since: str, until: str | None = None) -> list[dict]:
    """The captures of a merchant account posted in [since, until] (transactions index by_account)."""
    from common import ledger_read
    return [txn for txn in ledger_read.transactions_for_account(account_id, since, until)
            if txn.get("txn_type") == "capture"]

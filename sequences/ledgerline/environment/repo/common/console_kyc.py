"""Know-your-customer review of a merchant, as the console records it (docs/runbooks/console-kyc.md).

Onboarding collects the documents, risk reviews them. The console keeps where each merchant is
in that process under `kyc` on its record in `merchants`:

    requested   onboarding has asked the merchant for documents
    submitted   the merchant has sent them; onboarding has recorded what arrived
    in_review   risk is reviewing them
    verified    risk accepted them; `expires_on` says when they must be reviewed again
    rejected    risk did not accept them; onboarding may ask again

`expired` is never stored: a verified review whose `expires_on` has passed is expired from that
day on (effective_state). A record without `kyc` has no review recorded in the console.

What a state blocks is decided here and enforced by the console: a merchant whose review is
rejected or expired cannot be reinstated after a suspension and cannot open another merchant
account. Payouts and postings do not read the review.
"""

from __future__ import annotations

import datetime as dt

REQUESTED, SUBMITTED, IN_REVIEW, VERIFIED, REJECTED, EXPIRED = (
    "requested", "submitted", "in_review", "verified", "rejected", "expired")
UNRECORDED = "unrecorded"
STORED_STATES = (REQUESTED, SUBMITTED, IN_REVIEW, VERIFIED, REJECTED)

# state now -> {state it may move to: teams that may move it}. None: no review recorded yet.
TRANSITIONS = {
    None: {REQUESTED: ("onboarding", "risk")},
    REQUESTED: {SUBMITTED: ("onboarding", "support")},
    SUBMITTED: {IN_REVIEW: ("risk",), REQUESTED: ("onboarding", "risk")},
    IN_REVIEW: {VERIFIED: ("risk",), REJECTED: ("risk",), REQUESTED: ("risk",)},
    VERIFIED: {REQUESTED: ("onboarding", "risk")},
    REJECTED: {REQUESTED: ("onboarding", "risk")},
}

# What a merchant must send, by onboarding channel. Sales collects the company documents during
# contracting; self-serve merchants upload them, and also prove the payout bank account.
REQUIRED_DOCUMENTS = {
    "sales": ("company_registration", "director_identity", "bank_account"),
    "self_serve": ("company_registration", "director_identity", "bank_account", "proof_of_address"),
}
DOCUMENT_KINDS = ("company_registration", "director_identity", "bank_account", "proof_of_address", "other")

# A verified review is valid for three years unless a document expires sooner.
VALID_DAYS = 3 * 365
# The re-verification queue looks this far ahead by default.
DUE_SOON_DAYS = 60

BLOCKING = (REJECTED, EXPIRED)


class Refused(ValueError):
    def __init__(self, code: str, detail: str, status: int = 409):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail, self.status = code, detail, status


def stored_state(merchant: dict) -> str | None:
    return (merchant.get("kyc") or {}).get("state")


def effective_state(merchant: dict, today: dt.date) -> str:
    """The review's state on `today`: the stored state, `expired` for a verified review past its
    `expires_on`, `unrecorded` when the console has no review for the merchant."""
    kyc = merchant.get("kyc") or {}
    state = kyc.get("state")
    if state is None:
        return UNRECORDED
    if state == VERIFIED and kyc.get("expires_on") and dt.date.fromisoformat(kyc["expires_on"]) < today:
        return EXPIRED
    return state


def blocks(merchant: dict, today: dt.date) -> str | None:
    """Why the review stops a reinstatement or a new account (a sentence), or None."""
    state = effective_state(merchant, today)
    if state == REJECTED:
        return "its KYC review was rejected; onboarding must request documents again and risk verify them"
    if state == EXPIRED:
        return f"its KYC review expired on {merchant['kyc']['expires_on']}; it must be reviewed again"
    return None


def check_transition(merchant: dict, to: str, operator: str) -> None:
    current = stored_state(merchant)
    allowed = TRANSITIONS.get(current, {})
    if to not in allowed:
        moves = ", ".join(sorted(allowed)) or "nothing"
        raise Refused("wrong_state", f"the review is {current or 'not recorded'}; it can move to {moves}")
    if operator not in allowed[to]:
        raise Refused("forbidden", f"{operator} may not move a review to {to} ({', '.join(allowed[to])} may)", 403)


def check_documents(documents, channel: str) -> list[dict]:
    """The documents recorded at submission: [{"kind", "received_on", "expires_on"?}]. Every kind the
    channel requires must be there; dates are YYYY-MM-DD."""
    if not isinstance(documents, list) or not documents:
        raise Refused("invalid_request", "a submission lists the documents received", 400)
    out = []
    for document in documents:
        if not isinstance(document, dict) or document.get("kind") not in DOCUMENT_KINDS:
            raise Refused("invalid_request", f"a document needs a kind, one of {', '.join(DOCUMENT_KINDS)}", 400)
        clean = {"kind": document["kind"]}
        for name in ("received_on", "expires_on"):
            if document.get(name):
                try:
                    clean[name] = dt.date.fromisoformat(str(document[name])).isoformat()
                except ValueError:
                    raise Refused("invalid_request", f"{name} must be a date (YYYY-MM-DD)", 400) from None
        if "received_on" not in clean:
            raise Refused("invalid_request", "every document needs received_on", 400)
        out.append(clean)
    missing = [kind for kind in REQUIRED_DOCUMENTS.get(channel, REQUIRED_DOCUMENTS["self_serve"])
               if kind not in {d["kind"] for d in out}]
    if missing:
        raise Refused("documents_missing", f"a {channel} merchant also sends {', '.join(missing)}", 400)
    return out


def expiry(documents: list[dict], verified_on: dt.date) -> dt.date:
    """When a review verified on `verified_on` must be redone: VALID_DAYS later, or the day the
    first of its documents expires, whichever is sooner."""
    candidates = [verified_on + dt.timedelta(days=VALID_DAYS)]
    candidates += [dt.date.fromisoformat(d["expires_on"]) for d in documents if d.get("expires_on")]
    return min(candidates)


def apply_transition(merchant: dict, to: str, operator: str, at: str, note: str = "",
                     documents: list[dict] | None = None) -> dict:
    """The record's new `kyc` (the caller has checked the transition)."""
    kyc = dict(merchant.get("kyc") or {})
    entry = {"at": at, "by": operator, "from": kyc.get("state"), "to": to}
    if note:
        entry["note"] = note
    if to == REQUESTED:
        kyc.pop("documents", None)
        kyc.pop("expires_on", None)
        kyc["requested_at"] = at
    if to == SUBMITTED:
        kyc["documents"] = documents or []
        entry["documents"] = sorted(d["kind"] for d in kyc["documents"])
    if to == VERIFIED:
        verified_on = dt.date.fromisoformat(at[:10])
        kyc["verified_at"] = at
        kyc["expires_on"] = expiry(kyc.get("documents") or [], verified_on).isoformat()
        entry["expires_on"] = kyc["expires_on"]
    if to == REJECTED:
        kyc["rejected_at"] = at
    kyc.update(state=to, updated_at=at, updated_by=operator, history=list(kyc.get("history") or []) + [entry])
    return kyc


def due(merchants: list[dict], today: dt.date, within_days: int = DUE_SOON_DAYS) -> list[dict]:
    """The re-verification queue: merchants whose review expires within `within_days` or has
    expired, soonest first, with the days left (negative: overdue). Closed merchants are left out."""
    out = []
    for merchant in merchants:
        kyc = merchant.get("kyc") or {}
        if merchant.get("status") == "closed" or kyc.get("state") != VERIFIED or not kyc.get("expires_on"):
            continue
        left = (dt.date.fromisoformat(kyc["expires_on"]) - today).days
        if left <= within_days:
            out.append({"merchant_id": merchant["merchant_id"], "name": merchant.get("name", ""),
                        "expires_on": kyc["expires_on"], "days_left": left,
                        "state": effective_state(merchant, today)})
    return sorted(out, key=lambda row: (row["days_left"], row["merchant_id"]))


def summary(merchants: list[dict], today: dt.date) -> dict[str, int]:
    """How many merchants (not closed) are in each effective state."""
    counts: dict[str, int] = {}
    for merchant in merchants:
        if merchant.get("status") == "closed":
            continue
        state = effective_state(merchant, today)
        counts[state] = counts.get(state, 0) + 1
    return dict(sorted(counts.items()))

# Tenant offboarding

A customer that leaves gets a copy of what it can see, and then its data goes, on dates account management
agrees with it. This page is the rules; the export itself is docs/runbooks/export.md.

## The order

1. **Agree the dates.** Account management confirms with the customer when access ends and when the
   data is removed.
2. **Export.** Start an export of the tenant with `mv-export` (docs/runbooks/export.md, "Actions"). It
   holds what the customer sees in the portal: the shown assets, each record's public view, the
   original and every rendition kind in service, with a manifest and a SHA-256 per file (ADR 0018).
   Files of a tenant with its own key stay under that key in the export bucket (ADR 0010), so the
   customer's key must still be enabled when it downloads them.
3. **Check it before anyone sees it.** `python3 tools/audit_export.py --tenant <id> --export <id>`
   checks the manifest, the parts, every path against the key grammar and every kind against the
   registry; `--deep` also reads every file and compares its SHA-256. Withheld files (an asset that is
   not deliverable) are listed in the manifest, not silently left out: read them, and tell account
   management if any matter to the customer.
4. **Hand it over.** The `link` action gives a link to the export's `manifest.json`, valid one hour;
   the manifest names the parts. Exports are kept 21 days (`deploy/components/export.py`); a customer that needs longer gets a new export,
   not a longer lifetime.
5. **End access.** The customer removes its own webhook endpoints and revokes its share links, or
   account management asks us to. Shares stop working once the assets are gone in any case, because
   every share reads its asset when it is used (ADR 0026).
6. **Remove the data**, on the agreed date, by a release step written for that tenant: reviewed like
   code, safe to run again, and saying in its answer what it removed (every version of every object
   under the tenant's prefix, its records, and what other tables hold for it: search documents,
   shares, webhook items, analyses). Never by hand (ADR 0011).

## Rules

- **The export is a reading, not a snapshot of the account.** It is the customer's view through the
  delivery API (ADR 0022). Do not add files to it by copying from the content buckets.
- **Nothing is removed before the customer has confirmed its copy** in writing to account management,
  and before the agreed date.
- **The tenant record stays** after its data is removed, with its plan, contract and history, so that
  later questions (an invoice, an audit) can be answered. The console has no delete route on purpose.
- **A customer's key** is the customer's. After removal there is nothing of the tenant under it; the
  customer decides what to do with the key. We do not disable or delete it.
- **A development tenant** (`t-dev...`) is cleaned up the same way: there is no shortcut that only
  works for development tenants.

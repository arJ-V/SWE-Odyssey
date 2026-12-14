Sales operations merges duplicate accounts in the CRM. Today a merged account's billing lands under
`UNMAPPED`, its product activity stays on an account that no longer exists, and the account that survived
looks like a new customer. From now on everything that belonged to a merged account (subscriptions and MRR,
invoices and credit notes, product activity) counts under the account that survived, for every period, and
a merged account never appears on its own again except in what finance has already signed.

Ship it with `bin/dh deploy`; `bin/ducklint check` and `bin/dh build` must pass.

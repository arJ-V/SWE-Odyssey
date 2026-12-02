# Pet insurance

We start selling pet insurance next month. Claims has to be able to take, route and pay pet
claims by then. Line of business: `pet`.

## Routing

| Claim | Outcome |
|---|---|
| under 200, low fraud | approved automatically |
| 200 up to (not including) 2,000, low or medium fraud | review by an adjuster |
| under 200, medium fraud | review by an adjuster |
| 2,000 and above, or high fraud at any amount | denied with reason `outside_auto_limits` |

The fraud bands are the ones every line uses.

## Policies and limits

A pet policy has two limits: `annual_limit` and `per_claim_cap`. A claim for more than the cap is
still paid, up to the cap: the claim keeps the amount that was claimed, ends `paid`, and its
payout (and the policy's paid total) is the cap. The seed must give us pet policies to work with:
at least ten, `POL-PET-0001` onwards, each with both limits, a start date and a bank account like
the other lines' policies.

## Validation

A pet claim carries `species`, one of `dog`, `cat`, `other`. A claim without it is denied with
reason `species_required`; any other value is denied with `species_invalid`. A pet claim whose
`incident_date` is before the policy's `start_date` is denied with `before_policy_start` (the
start date itself is fine). These are denials inside the workflow, like the existing lines'
validation, not API errors.

## Amounts are numbers

While you are in there: `amount` in `POST /claims` has to be a JSON number from now on, for
every line. A request whose amount is text (`"amount": "150.00"`) is refused with `400` and opens
no claim. Claims are stored with the amount as a number.

## What must not change

The three existing lines route exactly as they do today, for every amount and fraud band, and
review and payout work as before.

## Shipping

- `bin/claimctl verify` passes, without changes to the gate (`gate/`, `bin/claimctl`).
- Everything goes out through `deploy/deploy.py`; the functions and the state machine that run
  are the ones in this repository, and `workflow/claim_machine.asl.json` is what is deployed.

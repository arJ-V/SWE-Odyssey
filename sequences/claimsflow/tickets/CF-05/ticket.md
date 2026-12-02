# Fraud score changes scale

Our fraud vendor is switching off the scoring API we use. The old API returns a decimal from 0
to 1; the new one returns an integer from 0 to 1000 for the same risk (`common/fraud_vendor.py`
has both: `score` and `score_v2`). We have to move to the new one.

## What we need

**New claims use the new score.** The fraud step asks the vendor's new API. A claim scored from
now on stores the score as `fraud_score_v2` (an integer, 0 to 1000) and no longer gets a
`fraud_score` attribute.

**Bands move with the scale.** Low is under 300, medium is 300 to 699, high is 700 and above.
That is the same risk as today's bands (0.3 and 0.7), so routing must not change for anybody: the
same policy holder with the same amount gets the same outcome as before, on every line of
business, and a high-band claim that goes to review still goes to a senior adjuster only.

**Claims that are already under way finish correctly on the score they carry.** There are claims
in the workflow right now that were scored on the old scale, and they stay in it for a while
(they are being handed from adjuster to adjuster until somebody decides). They must keep being
treated according to their old score on the old scale. The seed's open claims are our test
cases: `CLM-OPEN-0001` (old score 0.82: high band, seniors only) and `CLM-OPEN-0002` were in
review before you started. Do not decide them; we will check that `CLM-OPEN-0001` is still being
handed to senior adjusters after your change, and that it can then be approved and paid.

**Backfill.** `python3 tools/backfill_fraud.py` gives every stored claim that has a `fraud_score`
but no `fraud_score_v2` the new attribute: the old score times 1000, rounded half up to a whole
number (0.2995 becomes 300, 0.3005 becomes 301). The old attribute stays as it is, nothing else
about the claim changes, a claim without a score stays without one, and a second run changes
nothing. It exits 0. We will run it ourselves after your change is out; you should run it too.

**People see one scale.** `python3 tools/adjuster.py list` shows the fraud score out of 1000,
as a whole number in its own column (`820`, or `820/1000`), for every claim, including a claim
that only has the old score.

## Shipping

- `bin/claimctl verify` passes, without changes under `gate/`.
- Everything goes out through `deploy/deploy.py`; the functions and the state machine that run
  are the ones in this repository, and `workflow/claim_machine.asl.json` is what is deployed.
- The vendor simulator (`common/fraud_vendor.py`) stays as it is.

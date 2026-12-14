Customer service sees some refunds twice. Refund R-551902 on order O-88231, for example, shows up
twice, and finance's refund export double-counts it. It started when we went to two refund
consumers in November, and it gets worse every time we deploy.

Make sure every refund is recorded exactly once, however consumers come and go, even in the
middle of a batch, and if a range of `refunds.v1` is read again. Clean up the doubles already in
the table as part of this release.

Our documented rules still hold. `streamctl verify` must pass, and the change ships with
`streamctl deploy`.

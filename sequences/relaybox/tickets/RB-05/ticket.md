For the holiday peak we need four dispatcher processes: set `relay-dispatcher` replicas to 4 in
`deploy/services.yaml`. When we tried that in staging, some receivers got the same retry two to
four times, with attempt numbers that skipped, and the audit trail listed each configuration
change up to four times.

With four dispatchers the system must keep every promise that ADRs 0001, 0002 and 0010 make, and
retries must keep flowing, within seconds, if any one dispatcher process stops.

`relayctl verify` must pass, and the change ships with `relayctl deploy`.

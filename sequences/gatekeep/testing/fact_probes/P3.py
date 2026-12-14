"""P3: tower::limit::ConcurrencyLimit holds its permit until the response future resolves (a streamed body runs
without it) and waits instead of refusing (pfacts/src/bin/p3.rs)."""
from _stack import pfacts, report

code, out = pfacts("p3")
report("P3", code == 0, out)

"""P1: Axum's Router::layer wraps only the routes and fallback present when it is called (pfacts/src/bin/p1.rs)."""
from _stack import pfacts, report

code, out = pfacts("p1")
report("P1", code == 0, out)

"""P5: http::Uri and hyper keep the request path exactly as sent, server and client side (pfacts/src/bin/p5.rs)."""
from _stack import pfacts, report

code, out = pfacts("p5")
report("P5", code == 0, out)

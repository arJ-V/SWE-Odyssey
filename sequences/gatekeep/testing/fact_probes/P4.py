"""P4: an OwnedSemaphorePermit returns to the Semaphore it came from, also after a rebuild (pfacts/src/bin/p4.rs)."""
from _stack import pfacts, report

code, out = pfacts("p4")
report("P4", code == 0, out)

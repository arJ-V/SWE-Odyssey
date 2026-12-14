"""CB-02 start state: app.orders has the self-service columns cancelled_at and reinstated_at, and the
shop's admin view app.admin_orders_v, whose definition source describe prints, says which orders are
cancelled (status 'cancelled', or a cancelled_at with no later reinstated_at)."""
import sys
sys.path.insert(0, "/tmp/reachability")
from _probe import cdcctl, fact, done  # noqa: E402

o = cdcctl("source", "describe", "app.orders")
for col in ("cancelled_at", "reinstated_at"):
    fact(f"  {col} " in o, f"source describe app.orders lists {col}")
v = cdcctl("source", "describe", "app.admin_orders_v")
fact("definition:" in v, "source describe app.admin_orders_v prints the view's definition")
for word in ("cancelled_at", "reinstated_at", "'cancelled'", "state"):
    fact(word in v, f"the definition reads {word}")
done("CB-02")

# 2025-05-02: refund_rates double-counted refunds

**What happened.** `marts.refund_rates` joined refunds through invoice lines, so a refund of a
three-line invoice counted three times. April's refund rate was reported as 7.9 % (actual 2.6 %).

**Fixes.** The mart counts refund rows once. Marts get a review by the reading team's owner.

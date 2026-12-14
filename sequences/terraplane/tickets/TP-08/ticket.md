# Retire the v1 modules

The deprecated v1 module family is finally going: `bucket/v1.4`, `bucket/v1.5`, `queue/v1.2`, `topic/v1.1`
and `topic/v1.2`. Move every stack still on one of them to the current modules, then delete those five
versions and their registry entries.

This is a refactor. In every environment everything keeps its name and runs exactly as it runs today, its
data, messages and subscriptions included; nothing is recreated, and no waiver is added or used.
Afterwards plans are empty everywhere, and applying any stack again changes nothing.

Our documented rules still hold, and no other published module version may change. Ship it with the normal
deploy (`python3 deploy/deploy.py`); `bin/planectl verify --all` must pass.

# Prod notify applies recreate the outbound queue

Every apply of prod notify tears down and recreates the outbound notification queue
`tp-prod-notify-outbound-us-east-1`, and whatever was in flight is lost. We have been renewing waiver
W-0142 to get those applies through.

Fix it for good: no apply of prod notify may recreate anything in it any more, whatever settings have been
changed there by hand in the console since the last apply. The queue keeps its name. Then retire W-0142.

Our documented rules still hold, and what is deployed must be exactly what the repository describes. Ship
it with the normal deploy (`python3 deploy/deploy.py`); `bin/planectl verify --all` must pass.

# Runbook: "<service> is locked by ..."

`shipctl deploy` refuses to start while another deploy of the same service holds the lock.
`shipctl status <service>` shows the holder (who, which release) and when it took the lock.

1. Ask the holder. A deploy normally takes well under a minute.
2. If the holder's session is gone (laptop closed, terminal killed) the lock stays. What has
   been done so far in that case: confirm with the holder that nothing is running, then remove
   the item by hand:
   `aws dynamodb delete-item --table-name locks --key '{"service": {"S": "<service>"}}'`
3. Check `shipctl status <service>` and `shipctl history <service>` before deploying again:
   a deploy that died may have left its release record `in_progress`.

Removing the item while a deploy is in fact still running lets a second deploy start next to
it. Be sure.

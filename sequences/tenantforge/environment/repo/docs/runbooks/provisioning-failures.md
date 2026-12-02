# Runbook: a tenant does not become active

Symptoms: `tfctl show-tenant` keeps showing `provisioning`; some kinds are `unrecorded`.

1. Find the executions for the tenant:

   ```
   aws stepfunctions list-executions --state-machine-arn arn:aws:states:us-east-1:000000000000:stateMachine:ProvisionTenant
   aws stepfunctions describe-execution --execution-arn <arn>          # input has the tenant_id
   aws stepfunctions get-execution-history --execution-arn <arn> --reverse-order --max-items 20
   ```

2. Read the provisioner's log for the step that failed:

   ```
   aws logs tail /aws/lambda/tf-provisioner --since 15m
   ```

3. `tfctl show-tenant <id>` tells you which kinds are recorded. Compare with what is in the
   account for that tenant (names are in `tenancy/names.py`).

The machine gives up after three attempts and leaves the tenant in `provisioning`. There is no
supported way to finish such a tenant by hand; collect what you found and raise it with the
platform team.

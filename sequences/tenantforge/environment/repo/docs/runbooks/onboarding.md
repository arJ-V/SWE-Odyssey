# Runbook: onboarding a tenant

1. Create the tenant:

   ```
   curl -s -X POST "$API/tenants" -d '{"name": "Example Co", "tier": "basic", "request_id": "crm-48213"}'
   ```

   `$API` is the stage URL that `deploy.py --component control_api` prints. `tier` is `basic` or
   `pro`. `request_id` is the id of the request in the system that asked for the tenant; pass it
   whenever you have one. `tenant_id` may be given when the id was reserved beforehand, otherwise
   one is generated. The answer is `202` with the `tenant_id`.

2. Wait for it to become `active`: `bin/tfctl show-tenant <id>` shows the state and the status of
   every kind of resource. Provisioning normally takes a few seconds.

3. Hand the customer their API key: the key id is `resources.api_key.id` on the tenant;
   `aws apigateway get-api-key --api-key <id> --include-value` shows its value.

4. Smoke test: `tools/submit_job.py <id> --value ping --wait`.

If the tenant does not become active, see `provisioning-failures.md`.

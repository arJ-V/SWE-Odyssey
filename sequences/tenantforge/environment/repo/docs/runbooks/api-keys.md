# Runbook: API keys and usage plans

Each tier has a usage plan (`tf-basic`, `tf-pro`) attached to stage `prod` of `ControlAPI`. A
tenant's key is created by provisioning, named after the tenant, and added to its tier's plan; the
tenant's record holds the key id and the plan id.

`POST /tenants/{id}/jobs` requires the key in the `x-api-key` header. API Gateway rejects a request
whose key it does not accept with `403 {"message": "Forbidden"}` before `tf-control` runs;
`tf-control` answers `403` itself when the key is valid but belongs to another tenant.

```
aws apigateway get-usage-plans --query "items[].[id,name]" --output text
aws apigateway get-usage-plan-keys --usage-plan-id <plan id> --query "items[].[id,name]" --output text
aws apigateway get-api-key --api-key <key id> --include-value
```

Changing a tenant's tier (moving its key to the other plan) is done by hand today and must be
followed by updating the tenant's record through the platform team.

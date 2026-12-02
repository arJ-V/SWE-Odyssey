# Runbook: EdgeAPI

- The routes are in `edge/routes.yaml`; `python3 deploy/deploy.py --component edge` applies it.
- `python3 tools/call_service.py <route> [key=value ...]` calls a route the way clients do;
  `--info` shows which version answered.
- Find the API: `aws apigateway get-rest-apis --query "items[?name=='EdgeAPI'].id"`.
  Stage variables: `aws apigateway get-stage --rest-api-id <id> --stage-name prod --query variables`.
- A 502 from a route means API Gateway could not get an answer from what the route resolves
  to. Check the stage variable, that the alias exists (`shipctl status`), and the function's
  logs (`aws logs tail /aws/lambda/<service> --since 10m`).
- An unknown path answers 403 `Missing Authentication Token`.

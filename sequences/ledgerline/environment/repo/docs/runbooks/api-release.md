# Releasing LedgerAPI

Background: ADR-0007.

```sh
python3 deploy/deploy.py --component payments_api     # definition: routes, integrations, ll-intake
python3 deploy/deploy.py --component api_release      # publish the definition to the prod stage
```

Check the release from the workstation:

```sh
API=$(aws apigateway get-rest-apis --query "items[?name=='LedgerAPI'].id" --output text)
curl -s -X POST "$AWS_ENDPOINT_URL/restapis/$API/prod/_user_request_/captures" -d '{}'
```

A route that is defined but not released answers `403 {"message": "Missing Authentication
Token"}`: that is API Gateway saying the stage has no such route.

A function behind a route must exist before `payments_api` can point the route at it, so its
component deploys first.

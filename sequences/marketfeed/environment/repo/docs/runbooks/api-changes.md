# Runbook: changing the API

1. Edit `api/openapi.yaml`: paths, parameters, request schemas, `info.version`.
2. Write or change the operation's function in `services/catalog/ops.py`; the contract names it
   with `x-mf-handler`.
3. `bin/feedctl build-api`. It regenerates `api/generated/gateway.json` and
   `services/catalog/operations.py`, deploys `catalog_api` and releases stage `prod`.
   (`--no-deploy` only rewrites the files.)
4. `bin/feedctl verify`, then call the route:

```sh
API=$(aws apigateway get-rest-apis --query "items[?name=='CatalogAPI'].id" --output text)
curl -s -X PUT "http://localstack:4566/restapis/$API/prod/_user_request_/prices/SKU-00020" \
     -H 'content-type: application/json' -d '{"region": "eu", "price": "12.40"}'
curl -s "http://localstack:4566/restapis/$API/prod/_user_request_/prices/SKU-00020?region=eu"
```

Background and the conventions of the contract (retired operations, validation, versions):
`adr/0003-api-contract.md`. An unknown route is answered by the gateway with
`403 {"message": "Missing Authentication Token"}`.

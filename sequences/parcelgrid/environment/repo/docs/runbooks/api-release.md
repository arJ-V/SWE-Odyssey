# Runbook: releasing a change to the tracking API

The API's routes are defined in `deploy/components/tracking_api.py` (`ROUTES`). Deploying the
component brings the API's *definition* in line with that list, but customers call the stage
`prod`, and a stage keeps serving the deployment it was last given. A route that was added,
changed or removed is therefore not live after a plain deploy: a new route answers
`{"message": "Missing Authentication Token"}` on the stage until the API is released.

A release is tied to the `API_RELEASE` marker in the component:

1. Change `ROUTES` (and the handler in `services/tracking/`).
2. Give `API_RELEASE` a new value (we use `<year>.<month>.<n>`).
3. Deploy the component: `python3 deploy/deploy.py --component tracking_api`.

The component compares `API_RELEASE` with the release the stage is serving (stage variable
`release`) and creates a new deployment for the stage when they differ. With an unchanged
marker the stage is left alone, so redeploying the function never changes what customers can
call.

A route with a fixed answer (for example a retired endpoint that should say 410) is a `mock`
route in `ROUTES`; see `ensure_rest_api` in `deploy/support.py`.

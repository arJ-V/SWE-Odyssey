# Changing an API

1. Edit `ROUTES` in the API's component (`deploy/components/upload_api.py` or
   `delivery_api.py`) and the function's own routing.
2. Raise `REVISION` in the same component.
3. Deploy the component.
4. Call the new route on the stage URL (docs/api.md). A `403` with
   `Missing Authentication Token` means the stage does not serve the route.

Background: ADR 0008.

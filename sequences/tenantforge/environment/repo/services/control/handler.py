"""tf-control: the Lambda behind ControlAPI.

    POST /tenants                 create a tenant and start provisioning it
    GET  /tenants/{id}            the tenant's registry item
    POST /tenants/{id}/jobs       submit a job (needs the tenant's API key)
"""

from __future__ import annotations

from common import http
from common.log import log
from tenancy import registry

import jobs
import tenants

ROUTES = {
    ("POST", "/tenants"): tenants.create,
    ("GET", "/tenants/{id}"): tenants.show,
    ("POST", "/tenants/{id}/jobs"): jobs.submit,
}


def lambda_handler(event, context):
    route = ROUTES.get((event.get("httpMethod"), event.get("resource")))
    if route is None:
        return http.response(404, {"message": "no such route"})
    try:
        status, body = route(event)
    except http.HttpError as exc:
        return http.response(exc.status, dict(exc.extra, message=exc.message))
    except registry.TenantNotFound as exc:
        return http.response(404, {"message": f"no tenant {exc}"})
    log("request", method=event.get("httpMethod"), resource=event.get("resource"), status=status)
    return http.response(status, body)

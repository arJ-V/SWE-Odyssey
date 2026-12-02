"""The tracking API: REST API `TrackingAPI` (stage `prod`) in front of pg-tracking.

Route changes are released, not just deployed: see docs/runbooks/api-release.md.
"""

import support
from common import names

ORDER = 60
API_RELEASE = "2025.02.1"
ROUTES = [
    {"method": "GET", "path": "/parcels/{id}", "function": names.TRACKING},
    {"method": "GET", "path": "/parcels/{id}/poll", "function": names.TRACKING},
]


def deploy() -> None:
    support.ensure_service_function(names.TRACKING, "tracking")
    api_id = support.ensure_rest_api(names.API, ROUTES)
    support.release_stage(api_id, names.STAGE, API_RELEASE)
    support.log(f"tracking API: {support.stage_url(api_id, names.STAGE, '/parcels/<id>')}")

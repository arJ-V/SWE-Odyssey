"""Public API: function mf-catalog and REST API CatalogAPI, synced from api/generated/ and released."""

import apigw
import functions
import support

ORDER = 30


def deploy() -> None:
    for name in functions.of_component("catalog_api"):
        functions.deploy(name)
    api_id = apigw.sync()
    support.log(f"CatalogAPI: {support.stage_url(api_id, 'prod', '/prices/{sku}')}")

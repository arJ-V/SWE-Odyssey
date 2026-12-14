# Item page

The floor staff want a page per item. `GET /items/{sku}/page` serves an HTML page (status 200,
`text/html`) that shows the item's name in the element with id `name`, its stock on hand in
`on-hand` and its reserved quantity in `reserved`: the values `GET /items/{sku}` reports. The
page reads them from the API in the browser, so it stays right as stock moves without a
redeploy. An unknown sku answers `404` with `{"error": "not_found"}`.

Ship it with `bin/shelfctl deploy`; `bin/shelfctl verify` must pass.

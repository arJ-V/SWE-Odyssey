# crateline_client

The Ruby client we give partners who integrate with the Crateline ordering API in Ruby, and the one our
own scripts use. Plain Ruby (net/http and json), no runtime dependencies, Ruby 3.2 or later.

- `lib/`: the gem. `CratelineClient` and its resources and models.
- `test/`: its tests, against a stand-in transport (no network): `ruby sdk/ruby/test/run.rb`, or
  `rake test` in `sdk/ruby`.
- `docs/partner-api.md`: the partner API reference, the part of `docs/api.md` (main repository) that a
  customer key can use, with the gem's call for each endpoint.
- `crateline_client.rb`: 1.x was this one file; it now loads the gem, so old `require_relative`s work.

## Install

From a checkout: `gem build crateline_client.gemspec && gem install crateline_client-*.gem`. Partners get
the built gem from their account manager; we do not publish it.

## Use

```ruby
require "crateline_client"

client = CratelineClient.new("https://api.crateline.example", token: ENV.fetch("CRATELINE_TOKEN"))

me = client.customers.me                      # a customer key's own customer
order = client.orders.place(reference: "PO-1001",
                            lines: [{ product_id: 12, quantity: 4 }, { product_id: 31, quantity: 1 }],
                            submit: true)
order.lines.each { |l| puts "#{l.sku} x #{l.quantity}" }

client.invoices.each(overdue: true) do |invoice|
  client.invoices.save_pdf(invoice.id, "#{invoice.number}.pdf")
end
```

Every list has `list` (one page: `page:`, `per:` up to 200) and `each` (every record, page after page,
fetched as they are needed). Models convert times, dates and nested records; a field the API sends that
this version does not know is still there: `order["some_new_field"]`, and in `order.to_h`.

Staff keys can also use `client.staff` (credit and feature flags), `client.reports` and
`client.orders.picking_list`.

## Behavior worth knowing

- One connection per client, kept open. A client is not for sharing between threads.
- Cookies the API sets are kept and sent back, as a browser would (`client.connection.cookies`).
- A request that cannot connect, or that answers 502, 503 or 504, is sent again up to three times
  (`retries:`), after 0.2 s, 0.4 s and 0.6 s; then `CratelineClient::ConnectionFailed` or
  `CratelineClient::ServerError`. Any other error raises at once.
- Errors are `CratelineClient::Error` subclasses by the API's error code: `NotFound`, `Forbidden`,
  `Conflict`, `ValidationFailed` (with `fields`), `FeatureDisabled`, ... Each has `status`, `code`,
  `error_message`, `body` and the answer's `request_id`.
- `timeout:` (default 15 s) applies to connecting, writing and reading. The staff reports take longer:
  give their client a longer one.
- `logger:` (anything with `info`) gets one line per attempt.

## Versions

See `CHANGELOG.md`. The gem follows the API v1 as `docs/api.md` describes it; when the API adds a field,
the gem reads it with `[]` until a release gives it a method.

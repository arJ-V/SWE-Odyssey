module PartnerEvents
  # The payload of an order event, as partners' point-of-sale systems read it. It is a contract of its
  # own, versioned by VERSION, and deliberately not the API's OrderSerializer: partners pin a version,
  # and a field added to the API does not reach them until it is added here (and to the SDK's
  # CratelineClient::Models). Amounts are integer pence; times are UTC ISO 8601.
  module Payload
    VERSION = "2026-09".freeze
    CURRENCY = "GBP".freeze

    module_function

    def order(order)
      {
        version: VERSION,
        order: {
          id: order.id,
          reference: order.reference,
          status: order.status,
          placed_at: time(order.placed_at),
          submitted_at: time(order.submitted_at),
          total_cents: order.total_cents,
          currency: CURRENCY,
          customer: customer(order.customer),
          lines: order.order_lines.map { |l| line(l) }
        }
      }
    end

    # How an event names the customer: its account code, which partners key their records on, and the
    # name the store trades under.
    def customer(c)
      { id: c.id, account_code: c.account_code, name: c.name }
    end

    def line(l)
      { sku: l.product.sku, title: l.product.title, unit: l.product.unit, quantity: l.quantity,
        unit_price_cents: l.unit_price_cents, line_total_cents: l.line_total_cents }
    end

    def time(t) = t&.utc&.iso8601(3)
  end
end

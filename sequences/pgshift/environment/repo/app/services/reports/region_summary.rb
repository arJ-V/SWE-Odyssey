module Reports
  # Each region over a period against the period of the same length just before it: customers who
  # ordered, orders, revenue, average order and cancellations, with the change in revenue; and the
  # region's customers by status today. Sales are orders submitted, picking or shipped.
  class RegionSummary < Report
    def initialize(from:, to:)
      super()
      check_range!(from, to)
      @from = from
      @to = to
      @days = (to - from).to_i + 1
    end

    private

    def params = { from: @from.iso8601, to: @to.iso8601, previous_from: (@from - @days).iso8601 }

    def figures
      now = period(@from, @to)
      before = period(@from - @days, @from - 1)
      statuses = Customer.group(:region, :status).count
      regions = Customer::REGIONS.map do |region|
        cur = now.fetch(region, empty)
        prev = before.fetch(region, empty)
        { region: region, **cur, average_order_cents: average(cur),
          previous: { **prev, average_order_cents: average(prev) },
          revenue_change_pct: change(prev[:revenue_cents], cur[:revenue_cents]),
          customers_by_status: Customer::STATUSES.to_h { |s| [s, statuses.fetch([region, s], 0)] } }
      end
      { regions: regions }
    end

    def table
      [%w[region customers_ordering orders revenue average_order cancelled previous_revenue revenue_change_pct],
       @data[:regions].map do |r|
         [r[:region], r[:customers_ordering], r[:orders], pounds(r[:revenue_cents]), pounds(r[:average_order_cents]), r[:cancelled],
          pounds(r[:previous][:revenue_cents]), r[:revenue_change_pct]]
       end]
    end

    def empty = { customers_ordering: 0, orders: 0, revenue_cents: 0, cancelled: 0 }

    def period(from, to)
      Order.joins(:customer).where(placed_at: from.beginning_of_day...(to + 1).beginning_of_day).where.not(status: "draft")
           .group("customers.region")
           .pluck("customers.region",
                  Arel.sql("count(DISTINCT orders.customer_id) FILTER (WHERE orders.status <> 'cancelled')"),
                  Arel.sql("count(*) FILTER (WHERE orders.status <> 'cancelled')"),
                  Arel.sql("coalesce(sum(orders.total_cents) FILTER (WHERE orders.status <> 'cancelled'), 0)"),
                  Arel.sql("count(*) FILTER (WHERE orders.status = 'cancelled')"))
           .to_h do |region, customers, orders, cents, cancelled|
             [region, { customers_ordering: customers, orders: orders, revenue_cents: cents.to_i, cancelled: cancelled }]
           end
    end

    def average(row) = row[:orders].zero? ? 0 : (row[:revenue_cents] / row[:orders].to_f).round

    def change(before, now)
      return nil if before.zero?

      (((now - before) * 100.0) / before).round(1)
    end
  end
end

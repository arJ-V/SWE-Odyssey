module Reports
  # Sales by week: orders submitted (not drafts, not cancelled) by ISO week of placing, with lines,
  # cases and revenue, for all customers or one region, optionally for one product; and the period's
  # best sellers by cases. Weeks with no orders are shown as zero, so a chart has no gaps.
  class SalesByWeek < Report
    SOLD = %w[submitted picking shipped].freeze
    TOP = 20

    def initialize(from:, to:, region: nil, product_id: nil)
      super()
      check_range!(from, to)
      check_region!(region)
      @from = from
      @to = to
      @region = region
      @product_id = product_id&.to_i
    end

    private

    def params = { from: @from.iso8601, to: @to.iso8601, region: @region, product_id: @product_id }

    def figures
      by_week = lines.group(Arel.sql("date_trunc('week', orders.placed_at)"))
                     .pluck(Arel.sql("date_trunc('week', orders.placed_at)"), Arel.sql("count(DISTINCT orders.id)"), Arel.sql("count(*)"),
                            Arel.sql("sum(order_lines.quantity)"), Arel.sql("sum(order_lines.line_total_cents)"))
                     .to_h { |week, *rest| [week.to_date, rest] }
      weeks = each_week.map do |monday|
        orders, count, cases, cents = by_week.fetch(monday, [0, 0, 0, 0])
        { week: monday.iso8601, orders: orders, lines: count, cases: cases.to_i, revenue_cents: cents.to_i }
      end
      top = lines.joins(:product).group("products.id", "products.sku", "products.title")
                 .order(Arel.sql("sum(order_lines.quantity) DESC, products.sku")).limit(TOP)
                 .pluck("products.sku", "products.title", Arel.sql("sum(order_lines.quantity)"), Arel.sql("sum(order_lines.line_total_cents)"))
                 .map { |sku, title, cases, cents| { sku: sku, title: title, cases: cases.to_i, revenue_cents: cents.to_i } }
      { weeks: weeks, top_products: top,
        totals: { orders: weeks.sum { _1[:orders] }, lines: weeks.sum { _1[:lines] }, cases: weeks.sum { _1[:cases] },
                  revenue_cents: weeks.sum { _1[:revenue_cents] } } }
    end

    def table
      [%w[week orders lines cases revenue],
       @data[:weeks].map { |w| [w[:week], w[:orders], w[:lines], w[:cases], pounds(w[:revenue_cents])] }]
    end

    def lines
      scope = OrderLine.joins(order: :customer).where(orders: { status: SOLD, placed_at: @from.beginning_of_day...(@to + 1).beginning_of_day })
      scope = scope.where(customers: { region: @region }) if @region
      scope = scope.where(product_id: @product_id) if @product_id
      scope
    end

    def each_week
      monday = @from.beginning_of_week
      weeks = []
      while monday <= @to
        weeks << monday
        monday += 7
      end
      weeks
    end
  end
end

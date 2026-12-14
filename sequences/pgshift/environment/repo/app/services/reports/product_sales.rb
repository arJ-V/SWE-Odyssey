module Reports
  # Sales by product and calendar month: cases and revenue of each product sold in the period, month by
  # month, with its share of the period's revenue, the customers who bought it, and its change on the
  # same months a year earlier. For the buying team's range review: `?min_cases=` leaves out the long
  # tail, `?region=` narrows to a region's stores.
  class ProductSales < Report
    SOLD = %w[submitted picking shipped].freeze

    def initialize(from:, to:, region: nil, min_cases: 0)
      super()
      check_range!(from, to)
      check_region!(region)
      @from = from.beginning_of_month
      @to = to.end_of_month
      @region = region
      @min_cases = min_cases.to_i
    end

    private

    def params = { from: @from.iso8601, to: @to.iso8601, region: @region, min_cases: @min_cases }

    def figures
      now = monthly(@from, @to)
      year_before = totals(@from.prev_year, @to.prev_year)
      buyers = lines(@from, @to).group(:product_id).distinct.count("orders.customer_id")
      products = Product.where(id: now.keys.map(&:first).uniq).pluck(:id, :sku, :title, :unit).to_h { |id, *rest| [id, rest] }
      revenue = now.values.sum { |_, cents| cents }
      rows = now.group_by { |(id, _), _| id }.map do |id, months|
        sku, title, unit = products.fetch(id)
        cases = months.sum { |_, (c, _)| c }
        cents = months.sum { |_, (_, r)| r }
        last_year = year_before[id]
        { product_id: id, sku: sku, title: title, unit: unit, cases: cases, revenue_cents: cents,
          share_pct: revenue.zero? ? 0.0 : ((cents * 100.0) / revenue).round(2), customers: buyers.fetch(id, 0),
          months: months.sort_by { |(_, month), _| month }.map { |(_, month), (c, r)| { month: month.strftime("%Y-%m"), cases: c, revenue_cents: r } },
          cases_year_before: last_year&.first, cases_change_pct: change(last_year&.first, cases) }
      end
      rows.select! { |r| r[:cases] >= @min_cases }
      rows.sort_by! { |r| [-r[:revenue_cents], r[:sku]] }
      { products: rows, totals: { products: rows.size, cases: rows.sum { _1[:cases] }, revenue_cents: rows.sum { _1[:revenue_cents] } } }
    end

    def table
      [%w[sku title unit cases revenue share_pct customers cases_year_before cases_change_pct],
       @data[:products].map do |r|
         [r[:sku], r[:title], r[:unit], r[:cases], pounds(r[:revenue_cents]), r[:share_pct], r[:customers], r[:cases_year_before],
          r[:cases_change_pct]]
       end]
    end

    def lines(from, to)
      scope = OrderLine.joins(order: :customer).where(orders: { status: SOLD, placed_at: from.beginning_of_day...(to + 1).beginning_of_day })
      @region ? scope.where(customers: { region: @region }) : scope
    end

    # {[product_id, month] => [cases, revenue_cents]}
    def monthly(from, to)
      month = Arel.sql("date_trunc('month', orders.placed_at)")
      lines(from, to).group(:product_id, month)
                     .pluck(:product_id, month, Arel.sql("sum(order_lines.quantity)"), Arel.sql("sum(order_lines.line_total_cents)"))
                     .to_h { |id, m, cases, cents| [[id, m.to_date], [cases.to_i, cents.to_i]] }
    end

    def totals(from, to)
      lines(from, to).group(:product_id)
                     .pluck(:product_id, Arel.sql("sum(order_lines.quantity)"), Arel.sql("sum(order_lines.line_total_cents)"))
                     .to_h { |id, cases, cents| [id, [cases.to_i, cents.to_i]] }
    end

    def change(before, now)
      return nil if before.nil? || before.zero?

      (((now - before) * 100.0) / before).round(1)
    end
  end
end

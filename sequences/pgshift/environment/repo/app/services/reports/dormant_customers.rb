module Reports
  # Customers who have stopped ordering: active customers whose last sold order is more than `weeks`
  # weeks before `on` (or who never ordered), with how often they used to order, what they spent in the
  # 12 weeks before they went quiet, and anything they still owe. For the sales team's calls; the
  # region's quietest first by what they used to spend.
  class DormantCustomers < Report
    SOLD = %w[submitted picking shipped].freeze

    def initialize(weeks: 6, on: Date.current, region: nil)
      super()
      raise Invalid.new("weeks", "weeks must be between 2 and 52") unless (2..52).cover?(weeks.to_i)

      check_region!(region)
      @weeks = weeks.to_i
      @on = on
      @region = region
    end

    private

    def params = { weeks: @weeks, on: @on.iso8601, region: @region }

    def figures
      quiet_since = (@on - (@weeks * 7)).beginning_of_day
      last = Order.where(status: SOLD).where(placed_at: ...(@on + 1).beginning_of_day).group(:customer_id).maximum(:placed_at)
      customers = Customer.where(status: "active")
      customers = customers.where(region: @region) if @region
      quiet = customers.order(:account_code).to_a.reject { |c| last[c.id] && last[c.id] >= quiet_since }
      before = spend_before(quiet, last)
      owed = Invoice.where(customer_id: quiet.map(&:id), status: "issued").group(:customer_id).sum(:total_cents)
      rows = quiet.map do |c|
        orders, cents = before.fetch(c.id, [0, 0])
        { customer_id: c.id, account_code: c.account_code, name: c.name, region: c.region, contact_name: c.contact_name,
          last_order_at: last[c.id], weeks_quiet: last[c.id] ? ((@on.beginning_of_day - last[c.id]) / 1.week).floor : nil,
          orders_in_12_weeks_before: orders, spend_in_12_weeks_before_cents: cents, invoiced_unpaid_cents: owed.fetch(c.id, 0) }
      end
      rows.sort_by! { |r| [-r[:spend_in_12_weeks_before_cents], r[:account_code]] }
      { customers: rows, totals: { customers: rows.size, never_ordered: rows.count { _1[:last_order_at].nil? },
                                   spend_in_12_weeks_before_cents: rows.sum { _1[:spend_in_12_weeks_before_cents] } } }
    end

    def table
      [%w[account_code name region contact_name last_order_at weeks_quiet orders_in_12_weeks_before spend_in_12_weeks_before
          invoiced_unpaid],
       @data[:customers].map do |r|
         [r[:account_code], r[:name], r[:region], r[:contact_name], r[:last_order_at]&.utc&.iso8601, r[:weeks_quiet],
          r[:orders_in_12_weeks_before], pounds(r[:spend_in_12_weeks_before_cents]), pounds(r[:invoiced_unpaid_cents])]
       end]
    end

    # Orders and spend in the 12 weeks up to each customer's last order: {customer_id => [orders, cents]}.
    def spend_before(customers, last)
      ids = customers.map(&:id).select { |id| last[id] }
      return {} if ids.empty?

      Order.where(status: SOLD, customer_id: ids)
           .joins("JOIN (SELECT customer_id AS cid, max(placed_at) AS last_at FROM orders WHERE status IN ('submitted', 'picking', 'shipped') " \
                  "GROUP BY customer_id) l ON l.cid = orders.customer_id")
           .where("orders.placed_at > l.last_at - interval '12 weeks'")
           .group(:customer_id).pluck(:customer_id, Arel.sql("count(*)"), Arel.sql("sum(orders.total_cents)"))
           .to_h { |id, n, cents| [id, [n, cents.to_i]] }
    end
  end
end

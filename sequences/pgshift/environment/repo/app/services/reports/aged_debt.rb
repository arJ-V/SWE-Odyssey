module Reports
  # Finance's aged debt, worked out from the ledger itself: each customer's unpaid invoices (issued, less
  # the payments allocated to them) aged by days past their due date on `on`, in the usual buckets,
  # and the payments the bank file could not match, which reduce what the customer owes overall.
  # Customers who owe nothing are left out. Grouped by region with totals.
  #
  # It reads invoices and payments, not credit control's nightly balance cache, so it agrees with the
  # ledger to the minute and runs where every report runs (Reports::Snapshot).
  class AgedDebt < Report
    BUCKETS = %w[not_due days_1_30 days_31_60 days_61_90 over_90].freeze

    def initialize(on: Date.current, region: nil, min_cents: 1)
      super()
      check_region!(region)
      @on = on
      @region = region
      @min_cents = min_cents.to_i
    end

    private

    def params = { on: @on.iso8601, region: @region, min_cents: @min_cents }

    def figures
      rows = ApplicationRecord.connection.select_all(sql).to_a.map do |r|
        buckets = BUCKETS.to_h { |b| [b, r[b].to_i] }
        owed = buckets.values.sum
        { customer_id: r["customer_id"], account_code: r["account_code"], name: r["name"], region: r["region"], status: r["status"],
          credit_limit_cents: r["credit_limit_cents"].to_i, invoices: r["invoices"].to_i, oldest_due_on: r["oldest_due_on"]&.to_s,
          **buckets.transform_keys(&:to_sym), owed_cents: owed, unallocated_cents: r["unallocated"].to_i,
          net_cents: owed - r["unallocated"].to_i }
      end
      rows.select! { |r| r[:owed_cents] >= @min_cents }
      rows.sort_by! { |r| [-r[:over_90], -r[:owed_cents], r[:account_code]] }
      { customers: rows, regions: Customer::REGIONS.filter_map { |region| totals(rows.select { |r| r[:region] == region }, region) },
        totals: totals(rows, "all") }
    end

    def table
      header = %w[account_code name region status invoices oldest_due_on] + BUCKETS + %w[owed unallocated net]
      [header, @data[:customers].map do |r|
        [r[:account_code], r[:name], r[:region], r[:status], r[:invoices], r[:oldest_due_on]] +
          BUCKETS.map { |b| pounds(r[b.to_sym]) } + [pounds(r[:owed_cents]), pounds(r[:unallocated_cents]), pounds(r[:net_cents])]
      end]
    end

    def totals(rows, region)
      return nil if rows.empty? && region != "all"

      { region: region, customers: rows.size, **BUCKETS.to_h { |b| [b.to_sym, rows.sum { _1[b.to_sym] }] },
        owed_cents: rows.sum { _1[:owed_cents] }, unallocated_cents: rows.sum { _1[:unallocated_cents] } }
    end

    def sql
      on = sql_date(@on)
      region = @region ? "AND c.region = #{ApplicationRecord.connection.quote(@region)}" : ""
      <<~SQL
        WITH open_invoices AS (
          SELECT i.id, i.customer_id, i.due_on,
                 i.total_cents - coalesce((SELECT sum(p.amount_cents) FROM payments p
                                            WHERE p.invoice_id = i.id AND p.received_on <= #{on}), 0) AS owed
            FROM invoices i
           WHERE i.status = 'issued' AND i.issued_at < (#{on}::date + 1)
        ), unallocated AS (
          SELECT customer_id, sum(amount_cents) AS cents FROM payments
           WHERE invoice_id IS NULL AND received_on <= #{on} GROUP BY customer_id
        )
        SELECT c.id AS customer_id, c.account_code, c.name, c.region, c.status, c.credit_limit_cents,
               count(o.id) AS invoices, min(o.due_on) AS oldest_due_on,
               coalesce(sum(o.owed) FILTER (WHERE o.due_on >= #{on}), 0) AS not_due,
               coalesce(sum(o.owed) FILTER (WHERE #{on}::date - o.due_on BETWEEN 1 AND 30), 0) AS days_1_30,
               coalesce(sum(o.owed) FILTER (WHERE #{on}::date - o.due_on BETWEEN 31 AND 60), 0) AS days_31_60,
               coalesce(sum(o.owed) FILTER (WHERE #{on}::date - o.due_on BETWEEN 61 AND 90), 0) AS days_61_90,
               coalesce(sum(o.owed) FILTER (WHERE #{on}::date - o.due_on > 90), 0) AS over_90,
               coalesce(max(u.cents), 0) AS unallocated
          FROM customers c
          JOIN open_invoices o ON o.customer_id = c.id AND o.owed > 0
          LEFT JOIN unallocated u ON u.customer_id = c.id
         WHERE true #{region}
         GROUP BY c.id
      SQL
    end
  end
end

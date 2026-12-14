module Credit
  # Rebuilds the balance cache (customer_balances, ADR 0008) from issued invoices and payments: one row
  # per customer that owes anything, in one statement, so the cache is never half refreshed. Customers
  # who owe nothing lose their row. RefreshBalancesJob runs it every night at 01:00.
  class RefreshBalances
    def self.call(today: Date.current) = new(today).call

    def initialize(today)
      @today = today
    end

    def call
      conn = ApplicationRecord.connection
      today = conn.quote(@today)
      CustomerBalance.transaction do
        conn.execute(<<~SQL)
          WITH open_invoices AS (
            SELECT i.customer_id, i.id, i.due_on,
                   i.total_cents - coalesce((SELECT sum(p.amount_cents) FROM payments p WHERE p.invoice_id = i.id), 0) AS open_cents
              FROM invoices i
             WHERE i.status = 'issued'
          ), owed AS (
            SELECT customer_id, sum(open_cents) AS outstanding,
                   sum(open_cents) FILTER (WHERE due_on < #{today}) AS overdue,
                   min(due_on) FILTER (WHERE open_cents > 0) AS oldest
              FROM open_invoices
             GROUP BY customer_id
            HAVING sum(open_cents) > 0
          )
          INSERT INTO customer_balances (customer_id, outstanding_cents, overdue_cents, oldest_due_on, last_payment_on, refreshed_at)
          SELECT o.customer_id, o.outstanding, coalesce(o.overdue, 0), o.oldest,
                 (SELECT max(p.received_on) FROM payments p WHERE p.customer_id = o.customer_id), now()
            FROM owed o
          ON CONFLICT (customer_id) DO UPDATE
             SET outstanding_cents = EXCLUDED.outstanding_cents, overdue_cents = EXCLUDED.overdue_cents,
                 oldest_due_on = EXCLUDED.oldest_due_on, last_payment_on = EXCLUDED.last_payment_on,
                 refreshed_at = EXCLUDED.refreshed_at
        SQL
        conn.execute(<<~SQL)
          DELETE FROM customer_balances b
           WHERE NOT EXISTS (SELECT 1 FROM invoices i WHERE i.customer_id = b.customer_id AND i.status = 'issued')
        SQL
      end
      CustomerBalance.count
    end
  end
end

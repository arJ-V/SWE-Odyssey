module Credit
  # What each customer owes now, invoice by invoice: issued invoices less the payments matched to them
  # (ADR 0008). Unlike the balance cache this is live, so the dunning run and the aged-debt view see a
  # payment imported this morning. `as_of` cuts the ageing (a day's run reads as that day).
  class OpenInvoices
    Row = Struct.new(:invoice_id, :customer_id, :number, :issued_on, :due_on, :total_cents, :open_cents, keyword_init: true) do
      def days_overdue(on) = (on - due_on).to_i
      def overdue?(on) = due_on < on
    end

    def initialize(as_of: Date.current, customer_ids: nil)
      @as_of = as_of
      @customer_ids = customer_ids
    end

    # Rows of every open invoice, grouped by customer id.
    def by_customer
      rows.group_by(&:customer_id)
    end

    def rows
      @rows ||= begin
        scope = Invoice.where(status: "issued")
        scope = scope.where(customer_id: @customer_ids) if @customer_ids
        scope.joins("LEFT JOIN (SELECT invoice_id, sum(amount_cents) AS paid FROM payments GROUP BY invoice_id) p ON p.invoice_id = invoices.id")
             .where("invoices.total_cents > coalesce(p.paid, 0)")
             .order(:customer_id, :due_on, :number)
             .pluck(:id, :customer_id, :number, :issued_at, :due_on, :total_cents, Arel.sql("invoices.total_cents - coalesce(p.paid, 0)"))
             .map do |id, customer_id, number, issued_at, due_on, total, open|
               Row.new(invoice_id: id, customer_id: customer_id, number: number, issued_on: issued_at.to_date, due_on: due_on,
                       total_cents: total, open_cents: open.to_i)
             end
      end
    end

    # The ageing buckets credit control uses: not yet due, then days past due.
    BUCKETS = [["current", nil..0], ["1_30", 1..30], ["31_60", 31..60], ["61_90", 61..90], ["over_90", 91..]].freeze

    def self.age(rows, on)
      totals = BUCKETS.to_h { |name, _| [name, 0] }
      rows.each do |r|
        name, = BUCKETS.find { |_, range| range.cover?(r.days_overdue(on)) }
        totals[name] += r.open_cents
      end
      totals
    end
  end
end

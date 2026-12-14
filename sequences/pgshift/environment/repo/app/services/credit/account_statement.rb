module Credit
  # A statement of account on demand (GET /staff/dunning/statement/:customer_id, the PDF credit control
  # emails when a customer asks "what do we owe?"): every open invoice with what is left to pay on it,
  # the payments of the last PAYMENTS_DAYS days, and the totals by age. Unlike the month-end statement
  # (Statements::Export) it is live, so it shows this morning's payments; it is not sent to the print
  # vendor and is not recorded.
  class AccountStatement
    PAYMENTS_DAYS = 60

    def initialize(customer, today: Date.current)
      @customer = customer
      @today = today
    end

    def open_invoices = @open_invoices ||= OpenInvoices.new(as_of: @today, customer_ids: [@customer.id]).rows

    def recent_payments
      @recent_payments ||= Payment.includes(:invoice).where(customer_id: @customer.id, received_on: (@today - PAYMENTS_DAYS)..@today)
                                  .order(:received_on, :id).to_a
    end

    def buckets = OpenInvoices.age(open_invoices, @today)

    def as_json(*)
      { customer_id: @customer.id, account_code: @customer.account_code, name: @customer.name, as_of: @today.iso8601,
        open_invoices: open_invoices.map do |r|
          { number: r.number, issued_on: r.issued_on.iso8601, due_on: r.due_on.iso8601, total_cents: r.total_cents,
            open_cents: r.open_cents, days_overdue: [r.days_overdue(@today), 0].max }
        end,
        recent_payments: recent_payments.map do |p|
          { received_on: p.received_on.iso8601, amount_cents: p.amount_cents, bank_reference: p.bank_reference, invoice_number: p.invoice&.number }
        end,
        buckets: buckets, outstanding_cents: open_invoices.sum(&:open_cents) }
    end

    def lines
      out = ["Crateline Wholesale - Statement of Account", "As of #{@today.strftime('%-d %B %Y')}", "",
             @customer.name, @customer.legal_name.to_s, "Account: #{@customer.account_code}", "",
             format("%-16s %-10s %-10s %12s %12s", "Invoice", "Issued", "Due", "Amount", "To pay")]
      open_invoices.each do |r|
        out << format("%-16s %-10s %-10s %12.2f %12.2f%s", r.number, r.issued_on.iso8601, r.due_on.iso8601, r.total_cents / 100.0,
                      r.open_cents / 100.0, r.overdue?(@today) ? "  overdue" : "")
      end
      out << "" << "Payments received in the last #{PAYMENTS_DAYS} days"
      recent_payments.each do |p|
        out << format("%-10s %-16s %12.2f  %s", p.received_on.iso8601, p.bank_reference, p.amount_cents / 100.0, p.invoice&.number || "unallocated")
      end
      out << "(none)" if recent_payments.empty?
      out << ""
      buckets.each { |name, cents| out << format("%-12s %12.2f", name.tr("_", "-").sub("over-90", "over 90"), cents / 100.0) }
      out << format("%-12s %12.2f", "Total", open_invoices.sum(&:open_cents) / 100.0)
    end

    def pdf = Crateline::PdfWriter.render(lines)
  end
end

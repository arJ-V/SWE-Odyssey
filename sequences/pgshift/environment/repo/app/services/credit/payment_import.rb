module Credit
  # The bank's daily file of payments received (ADR 0008): CSV with `received_on`, `bank_reference`,
  # `account_code`, `invoice_number` (may be empty) and `amount` (pounds and pence). Payments are added
  # in one statement, keyed by the bank's reference, so a file imported twice adds nothing. An invoice
  # whose payments now cover its total is marked paid. The file is read with Imports::CsvFile (the bundle
  # has no CSV library).
  class PaymentImport
    Result = Struct.new(:read, :added, :unmatched, :paid, keyword_init: true)

    def self.call(path) = new(path).call

    def initialize(path)
      @path = path
    end

    def call
      rows = Imports::CsvFile.new(@path, required: %w[received_on bank_reference account_code amount],
                                         optional: %w[invoice_number]).rows.map(&:values)
      customers = Customer.where(account_code: rows.map { |r| r["account_code"] }.uniq).pluck(:account_code, :id).to_h
      invoices = Invoice.where(number: rows.filter_map { |r| r["invoice_number"].presence }).pluck(:number, :id, :customer_id)
                        .to_h { |number, id, customer_id| [number, [id, customer_id]] }
      now = Time.current
      payments = []
      unmatched = 0
      rows.each do |r|
        customer_id = customers[r["account_code"]]
        unless customer_id
          unmatched += 1
          next
        end
        invoice_id, invoice_customer = invoices[r["invoice_number"].to_s]
        invoice_id = nil unless invoice_customer == customer_id
        payments << { customer_id: customer_id, invoice_id: invoice_id, amount_cents: (BigDecimal(r.fetch("amount")) * 100).to_i,
                      received_on: Date.iso8601(r.fetch("received_on")), bank_reference: r.fetch("bank_reference"),
                      created_at: now, updated_at: now }
      end
      added = 0
      paid = 0
      Payment.transaction do
        added = payments.empty? ? 0 : Payment.insert_all(payments, unique_by: :bank_reference, returning: [:id]).rows.size
        paid = mark_paid(payments.filter_map { |p| p[:invoice_id] }.uniq, now)
      end
      Result.new(read: rows.size, added: added, unmatched: unmatched, paid: paid)
    end

    private

    def mark_paid(invoice_ids, now)
      return 0 if invoice_ids.empty?

      covered = Invoice.where(id: invoice_ids, status: "issued")
                       .where("invoices.total_cents <= (SELECT coalesce(sum(p.amount_cents), 0) FROM payments p WHERE p.invoice_id = invoices.id)")
      Invoice.where(id: covered.select(:id)).update_all(status: "paid", updated_at: now)
    end
  end
end

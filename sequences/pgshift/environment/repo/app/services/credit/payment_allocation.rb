module Credit
  # Credit control matches a payment the bank file could not match (no invoice number, or another
  # customer's) to one of its customer's invoices by hand (POST /staff/payments/:id/allocate). The
  # invoice is marked paid once its matched payments cover it, as the import does (ADR 0008).
  module PaymentAllocation
    class Refused < StandardError; end

    module_function

    def allocate!(payment, invoice_number)
      Payment.transaction do
        payment.lock!
        raise Refused, "payment #{payment.bank_reference} is matched to an invoice already" if payment.invoice_id

        invoice = Invoice.find_by(number: invoice_number.to_s.strip.upcase)
        raise Refused, "no invoice #{invoice_number}" unless invoice
        raise Refused, "#{invoice.number} is not this customer's" unless invoice.customer_id == payment.customer_id
        raise Refused, "#{invoice.number} is #{invoice.status}" unless invoice.status == "issued"

        payment.update!(invoice: invoice)
        invoice.update!(status: "paid") if Payment.where(invoice_id: invoice.id).sum(:amount_cents) >= invoice.total_cents
        payment
      end
    end

    # Unmatched payments of a customer that would settle `invoice` on their own, best first: the
    # staff console offers them when credit control opens an overdue invoice.
    def suggestions(invoice)
      Payment.where(customer_id: invoice.customer_id, invoice_id: nil)
             .order(Arel.sql("abs(amount_cents - #{invoice.total_cents.to_i})"), :received_on).limit(5).to_a
    end
  end
end

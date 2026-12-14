module Invoices
  # The invoice as a PDF (GET /invoices/:id/pdf). Finance tracks which invoices a customer has fetched:
  # each download stamps downloaded_at.
  class Pdf
    def self.call(invoice)
      invoice.update_column(:downloaded_at, Time.current)
      Crateline::PdfWriter.render(lines(invoice))
    end

    def self.lines(invoice)
      customer = invoice.customer
      header = if Crateline::Flags.enabled?(:pdf_v2, customer)
                 ["INVOICE #{invoice.number}", customer.legal_name, "Trading as #{customer.name}",
                  "Due #{invoice.due_on.iso8601}"]
               else
                 ["Crateline Wholesale - Invoice", invoice.number, customer.name]
               end
      header + ["", "Account: #{customer.account_code}", "Order: #{invoice.order.reference}",
                "Issued: #{invoice.issued_at.to_date.iso8601}", "Due: #{invoice.due_on.iso8601}",
                format("Total: %.2f", invoice.total_cents / 100.0), "Status: #{invoice.status}"]
    end
  end
end

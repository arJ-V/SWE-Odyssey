class CratelineClient
  module Resources
    # /invoices. An issued invoice never changes; a correction is a new invoice.
    class Invoices < Base
      FILTERS = %i[status overdue issued_after issued_before].freeze

      # One page, newest first. Filters: status:, overdue: true, issued_after:, issued_before:.
      def list(page: 1, per: 50, **filters)
        page_of(Invoice, path("invoices"), filters!(filters), page: page, per: per)
      end

      def each(**filters, &block)
        all = lister(Invoice, path("invoices"), filters!(filters))
        block ? all.each(&block) : all.each
      end

      def find(id) = one(Invoice, connection.get(path("invoices", id!(id))))

      # The invoice as PDF bytes (a String, binary). The API records the download.
      def pdf(id)
        connection.get_raw(path("invoices", id!(id), "pdf"), accept: "application/pdf").body.b
      end

      # Writes the PDF to `file` and answers its path.
      def save_pdf(id, file)
        File.binwrite(file, pdf(id))
        file
      end

      # What the key's customer owes on issued invoices, from the invoices themselves (credit control's
      # own figure is the customer's outstanding_cents, as of its last refresh).
      def open_total_cents = each(status: "issued").sum(&:total_cents)

      private

      def filters!(filters)
        unknown = filters.keys - FILTERS
        raise ArgumentError, "invoices cannot be filtered by #{unknown.join(', ')}" if unknown.any?

        compact(filters)
      end
    end
  end
end

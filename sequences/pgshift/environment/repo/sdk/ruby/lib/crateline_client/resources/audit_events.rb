class CratelineClient
  module Resources
    # /audit_events: the trail of one customer, order, invoice or product, oldest first.
    class AuditEvents < Base
      SUBJECTS = %w[customers orders invoices products].freeze

      def trail(subject_table, subject_id, page: 1, per: 200)
        table = subject_table.to_s
        raise ArgumentError, "audit events are kept for #{SUBJECTS.join(', ')}, not #{table}" unless SUBJECTS.include?(table)

        page_of(AuditEvent, path("audit_events"), { "subject_table" => table, "subject_id" => id!(subject_id) }, page: page, per: per)
      end

      def for_order(id, **opts) = trail("orders", id, **opts)
      def for_invoice(id, **opts) = trail("invoices", id, **opts)
      def for_customer(id, **opts) = trail("customers", id, **opts)
    end
  end
end

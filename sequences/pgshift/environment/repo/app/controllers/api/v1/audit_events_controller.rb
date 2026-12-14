module Api
  module V1
    # The audit trail of one record: ?subject_table=orders&subject_id=42. A customer key sees the trail
    # of its own customer, orders and invoices.
    class AuditEventsController < BaseController
      SUBJECTS = %w[customers orders invoices products].freeze

      def index
        table = params.require(:subject_table)
        id = params.require(:subject_id).to_i
        Crateline::Errors.raise!(:bad_request, "unknown subject_table #{table}") unless SUBJECTS.include?(table)
        visible!(table, id) unless staff?
        events, meta = paginate(AuditEvent.for_subject(table, id))
        render_data(AuditEventSerializer.many(events), meta: meta)
      end

      private

      def visible!(table, id)
        own = case table
              when "customers" then id == current_key.customer_id
              when "orders" then Order.where(id: id, customer_id: current_key.customer_id).exists?
              when "invoices" then Invoice.where(id: id, customer_id: current_key.customer_id).exists?
              else true
              end
        Crateline::Errors.raise!(:not_found, "not found") unless own
      end
    end
  end
end

module Api
  module V1
    module Staff
      # Payments from the bank file (ADR 0008): credit control's list, and matching an unmatched payment to
      # an invoice by hand.
      class PaymentsController < BaseController
        # GET /staff/payments?unmatched=true&customer_id=&since=
        def index
          scope = Payment.includes(:customer, :invoice).order(received_on: :desc, id: :desc)
          scope = scope.where(invoice_id: nil) if ActiveModel::Type::Boolean.new.cast(params[:unmatched])
          scope = scope.where(customer_id: params[:customer_id]) if params[:customer_id].present?
          scope = scope.where(received_on: Date.iso8601(params[:since])..) if params[:since].present?
          payments, meta = paginate(scope)
          render_data(payments.map { |p| json(p) }, meta: meta)
        rescue Date::Error
          Crateline::Errors.raise!(:bad_request, "since must be a date (YYYY-MM-DD)", fields: { "since" => ["is not a date"] })
        end

        # POST /staff/payments/:id/allocate {"invoice_number": "INV-2026-000123"}
        def allocate
          payment = Payment.find(params[:id])
          Credit::PaymentAllocation.allocate!(payment, params.require(:invoice_number))
          render_data(json(payment.reload))
        rescue Credit::PaymentAllocation::Refused => e
          Crateline::Errors.raise!(:validation_failed, e.message, fields: { "invoice_number" => [e.message] })
        end

        # GET /staff/payments/suggestions?invoice_number=: unmatched payments of the invoice's customer that
        # would settle it, closest amount first.
        def suggestions
          invoice = Invoice.find_by!(number: params.require(:invoice_number).to_s.strip.upcase)
          render_data(Credit::PaymentAllocation.suggestions(invoice).map { |p| json(p) },
                      meta: { invoice_number: invoice.number, total_cents: invoice.total_cents })
        end

        private

        def json(p)
          { id: p.id, customer_id: p.customer_id, account_code: p.customer.account_code, amount_cents: p.amount_cents,
            received_on: p.received_on.iso8601, bank_reference: p.bank_reference, invoice_number: p.invoice&.number,
            invoice_status: p.invoice&.status }
        end
      end
    end
  end
end

module Api
  module V1
    class InvoicesController < BaseController
      def index
        invoices, meta = ActiveRecord::Base.connected_to(role: :reading) do
          scope = scoped(Invoice.includes(:customer, :order)).order(issued_at: :desc, id: :desc)
          scope = scope.where(status: params[:status]) if params[:status].present?
          scope = scope.overdue if params[:overdue] == "true"
          scope = scope.where(issued_at: time_param(:issued_after)..) if params[:issued_after].present?
          scope = scope.where(issued_at: ..time_param(:issued_before)) if params[:issued_before].present?
          paginate(scope)
        end
        render_data(InvoiceSerializer.many(invoices), meta: meta)
      end

      def show
        render_data(InvoiceSerializer.one(find_invoice))
      end

      def pdf
        invoice = find_invoice
        send_data Invoices::Pdf.call(invoice), type: "application/pdf", disposition: "inline",
                                              filename: "#{invoice.number}.pdf"
      end

      private

      def find_invoice = scoped(Invoice.includes(:customer, :order)).find(params[:id])
    end
  end
end

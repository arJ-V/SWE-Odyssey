module Api
  module V1
    module Staff
      # The order desk: every customer's orders with the filters the desk uses, one order with its
      # history (the audit trail and the partner events it made), and cancelling for a customer on the
      # phone. Customers' own order endpoints are /api/v1/orders.
      class OrdersController < BaseController
        STATUSES = Order::STATUSES
        EXPORT_MAX = 10_000

        # GET /staff/orders?status=&region=&customer_id=&placed_after=&placed_before=&min_total_cents=&q=
        def index
          orders, meta = paginate(filtered(Order.includes(:customer).order(placed_at: :desc, id: :desc)))
          render_data(OrderSerializer.many(orders), meta: meta.merge(statuses: STATUSES))
        end

        # GET /staff/orders/export?...: the same filters, every matching order (up to EXPORT_MAX) as CSV for
        # the desk's spreadsheet: one row per order, its customer and totals.
        def export
          orders = filtered(Order.includes(:customer).order(placed_at: :desc, id: :desc)).limit(EXPORT_MAX).to_a
          header = %w[order_id reference status placed_at submitted_at account_code customer_name region total_cents]
          rows = orders.map do |o|
            [o.id, o.reference, o.status, o.placed_at.utc.iso8601, o.submitted_at&.utc&.iso8601, o.customer.account_code,
             o.customer.name, o.customer.region, o.total_cents]
          end
          csv = ([header] + rows).map { |r| Imports::CsvFile.line(r) }.join
          send_data csv, type: "text/csv", filename: "orders-#{Time.current.utc.strftime('%Y%m%d-%H%M')}.csv"
        end

        # GET /staff/orders/:id
        def show
          order = Order.includes(:customer, :invoice, order_lines: :product).find(params[:id])
          render_data(OrderSerializer.one(order).merge(
                        invoice: order.invoice && { number: order.invoice.number, status: order.invoice.status,
                                                    due_on: order.invoice.due_on },
                        history: AuditEvent.for_subject("orders", order.id).map { |e| AuditEventSerializer.one(e) },
                        partner_events: OrderEvent.for_order(order.id).map(&:as_staff_json)
                      ))
        end

        # POST /staff/orders {"order": {"customer_id", "reference", "lines": [{"sku", "quantity"}], "submit": true}}:
        # an order taken on the phone (StaffConsole::PhoneOrders).
        def create
          attrs = params.require(:order).permit(:customer_id, :reference, :submit, lines: %i[sku quantity])
          lines = Array(attrs[:lines]).map { |l| { sku: l[:sku], quantity: l[:quantity] } }
          order = StaffConsole::PhoneOrders.place!(Customer.find(attrs.require(:customer_id)), reference: attrs.require(:reference),
                                                   lines: lines, submit: ActiveModel::Type::Boolean.new.cast(attrs[:submit]))
          render_data(OrderSerializer.one(order.reload), status: :created)
        rescue StaffConsole::PhoneOrders::Refused => e
          Crateline::Errors.raise!(:validation_failed, e.message, fields: e.fields)
        end

        # POST /staff/orders/:id/cancel {"reason": "..."}: as the customer's own bulk cancel would, for one
        # order; the partner hears of it through the reconcile pass this runs at once.
        def cancel
          order = Order.find(params[:id])
          reason = params.require(:reason)
          cancelled = Orders::BulkCancel.call(ids: [order.id])
          if cancelled.empty?
            Crateline::Errors.raise!(:conflict, "order #{order.reference} is #{order.status}#{' and invoiced' if order.invoice} " \
                                                "and cannot be cancelled")
          end
          PartnerEvents::Reconcile.call(since: nil, order_ids: cancelled)
          Rails.logger.info("staff cancel of order #{order.id} by #{Crateline::Current.actor}: #{reason}")
          render_data(OrderSerializer.one(order.reload))
        end

        private

        def filtered(scope)
          if params[:status].present?
            statuses = params[:status].to_s.split(",")
            unknown = statuses - STATUSES
            Crateline::Errors.raise!(:bad_request, "unknown status #{unknown.join(', ')}", fields: { "status" => ["is not known"] }) if unknown.any?
            scope = scope.where(status: statuses)
          end
          scope = scope.where(customer_id: params[:customer_id]) if params[:customer_id].present?
          scope = scope.where(customer_id: Customer.where(region: params[:region]).select(:id)) if params[:region].present?
          scope = scope.where(placed_at: time_param(:placed_after)..) if params[:placed_after].present?
          scope = scope.where(placed_at: ..time_param(:placed_before)) if params[:placed_before].present?
          scope = scope.where(total_cents: Integer(params[:min_total_cents])..) if params[:min_total_cents].present?
          scope = scope.where(reference: params[:q].to_s.strip) if params[:q].present?
          scope
        end
      end
    end
  end
end

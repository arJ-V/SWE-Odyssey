module Orders
  # A draft order is submitted: priced, its stocked lines reserved (Warehouse::Reservations), timestamped,
  # and queued for invoicing (IssueInvoiceJob).
  class Submit
    def self.call(order) = new(order).call

    def initialize(order)
      @order = order
    end

    def call
      unless @order.draft?
        Crateline::Errors.raise!(:conflict, "order #{@order.id} is #{@order.status}; only a draft order can be submitted")
      end
      if @order.order_lines.empty?
        Crateline::Errors.raise!(:validation_failed, "an order needs at least one line", fields: { "lines" => ["can't be empty"] })
      end
      Warehouse::Reservations.reserve(@order) do
        @order.recalculate_total
        @order.update!(status: "submitted", submitted_at: Time.current)
        IssueInvoiceJob.enqueue(order_id: @order.id)
      end
      @order
    rescue Warehouse::Reservations::Short => e
      Crateline::Errors.raise!(:validation_failed, e.message,
                               fields: { "lines" => e.shortages.map { |s| "#{s[:sku]}: #{s[:available]} available" } })
    end
  end
end

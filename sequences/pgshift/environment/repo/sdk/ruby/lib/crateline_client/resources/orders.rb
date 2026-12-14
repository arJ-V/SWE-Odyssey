class CratelineClient
  module Resources
    # /orders and their lines. An order is a draft until it is submitted; only a draft's lines change.
    class Orders < Base
      FILTERS = %i[status reference placed_after placed_before customer_id].freeze

      # One page, newest first, without lines. Filters: status:, reference:, placed_after:,
      # placed_before: (Time or ISO 8601), customer_id: (staff).
      def list(page: 1, per: 50, **filters)
        page_of(Order, path("orders"), filters!(filters), page: page, per: per)
      end

      def each(**filters, &block)
        all = lister(Order, path("orders"), filters!(filters))
        block ? all.each(&block) : all.each
      end

      # With lines.
      def find(id) = one(Order, connection.get(path("orders", id!(id))))

      # The order with this reference (the key's customer's, or any customer's for staff), or nil.
      def find_by_reference(reference)
        found = list(reference: reference, per: 1).first
        found && find(found.id)
      end

      # A draft. Staff give customer_id:.
      def create(reference:, customer_id: nil)
        body = { reference: reference }
        body[:customer_id] = customer_id if customer_id
        one(Order, connection.post(path("orders"), { order: body }))
      end

      def update(id, reference:) = one(Order, connection.patch(path("orders", id!(id)), { order: { reference: reference } }))

      # Submits a draft with at least one line: reserves stocked products and queues the invoice. A
      # product short of stock raises ValidationFailed and the order stays a draft.
      def submit(id) = one(Order, connection.post(path("orders", id!(id), "submit")))

      # Cancels the drafts and not yet invoiced orders among ids; answers the ids cancelled. Customer
      # keys need the bulk_cancel feature (FeatureDisabled otherwise).
      def bulk_cancel(ids)
        Array(connection.post(path("orders", "bulk_cancel"), { ids: Array(ids).map { |i| id!(i) } }).data)
      end

      def add_line(order_id, product_id:, quantity:)
        line = { product_id: id!(product_id), quantity: Integer(quantity) }
        OrderLine.new(connection.post(path("orders", id!(order_id), "lines"), { line: line }).data)
      end

      def update_line(order_id, line_id, quantity:)
        OrderLine.new(connection.patch(path("orders", id!(order_id), "lines", id!(line_id)), { line: { quantity: Integer(quantity) } }).data)
      end

      def remove_line(order_id, line_id)
        connection.delete(path("orders", id!(order_id), "lines", id!(line_id)))
        nil
      end

      # A draft with its lines in one call: create, then a line per {product_id:, quantity:}. If a line
      # fails, the draft is left as it is (with the lines added so far) and the error raised; the
      # draft's id is on the error as #order_id.
      def place(reference:, lines:, customer_id: nil, submit: false)
        order = create(reference: reference, customer_id: customer_id)
        begin
          lines.each { |l| add_line(order.id, product_id: l.fetch(:product_id), quantity: l.fetch(:quantity)) }
          submit ? self.submit(order.id) : find(order.id)
        rescue Error => e
          e.define_singleton_method(:order_id) { order.id }
          raise
        end
      end

      # Staff: the warehouse's picking list.
      def picking_list(id) = one(PickingList, connection.get(path("orders", id!(id), "picking_list")))

      private

      def filters!(filters)
        unknown = filters.keys - FILTERS
        raise ArgumentError, "orders cannot be filtered by #{unknown.join(', ')}" if unknown.any?

        compact(filters)
      end
    end
  end
end

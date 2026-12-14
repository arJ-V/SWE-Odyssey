module Warehouse
  # Stock reservations (ADR 0009). Submitting an order reserves its lines' cases of every product the
  # warehouse stocks (a stock_levels row); an order that wants more than is available is refused and
  # stays a draft. Reservations of one product are serialized with the house lock (Crateline::Locks), so
  # two orders can never both take the last cases.
  module Reservations
    class Short < StandardError
      attr_reader :shortages

      def initialize(shortages)
        @shortages = shortages
        super("not enough stock: #{shortages.map { |s| "#{s[:sku]} (#{s[:available]} available)" }.join(', ')}")
      end
    end

    module_function

    # Reserves `order`'s stocked lines and runs the block (which saves the order) in the same
    # transaction. Raises Short, reserving nothing, when any stocked product is short.
    def reserve(order)
      wanted = order.order_lines.group_by(&:product_id).transform_values { |lines| lines.sum(&:quantity) }
      stocked = StockLevel.where(product_id: wanted.keys).order(:product_id).pluck(:product_id)
      return ApplicationRecord.transaction { yield } if stocked.empty?

      with_locks(stocked.map { |id| "stock:#{id}" }) do
        ApplicationRecord.transaction do
          levels = StockLevel.where(product_id: stocked).includes(:product).order(:product_id).to_a
          short = levels.select { |l| l.available < wanted.fetch(l.product_id) }
          raise Short, short.map { |l| { sku: l.product.sku, product_id: l.product_id, available: l.available } } if short.any?

          levels.each do |l|
            StockLevel.where(product_id: l.product_id).update_all(["reserved = reserved + ?, updated_at = now()", wanted.fetch(l.product_id)])
          end
          yield
        end
      end
    end

    # Gives back an order's reservations (cancelled before picking, or picked).
    def release(order)
      order.order_lines.group_by(&:product_id).each do |product_id, lines|
        StockLevel.where(product_id: product_id).update_all(["reserved = greatest(reserved - ?, 0), updated_at = now()", lines.sum(&:quantity)])
      end
    end

    def with_locks(names, &block)
      return yield if names.empty?

      Crateline::Locks.with_lock(names.first) { with_locks(names.drop(1), &block) }
    end
  end
end

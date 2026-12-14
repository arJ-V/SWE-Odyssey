module Imports
  # Applies a draft price list (`bin/rails imports:apply_price_lists`, every morning at 05:00, or the
  # staff console): new prices for the products it lists and the products it adds, in one transaction,
  # then a reprice of every draft order holding a product whose price changed (RepriceOrderJob).
  #
  # Products are audited by the app (db/audited_tables.yml), and these writes are bulk statements that
  # skip the model's callbacks, so the events Auditable would have written are written here, through
  # AuditEvent.record_all!, with the same shape and the actor of the run.
  class PriceListApply
    class Refused < StandardError; end

    Result = Struct.new(:list, :changed, :added, :repriced, keyword_init: true) do
      def summary = "#{list.reference}: #{changed} price(s) changed, #{added} product(s) added, #{repriced} draft order(s) to reprice"
    end

    def self.call(list, by: Crateline::Current.actor, today: Date.current) = new(list, by: by, today: today).call

    # Applies every draft list whose date has come, oldest first.
    def self.due(by: Crateline::Current.actor, today: Date.current)
      ::PriceList.due(today).order(:effective_on, :id).map { |list| call(list, by: by, today: today) }
    end

    def initialize(list, by:, today:)
      @list = list
      @by = by
      @today = today
    end

    def call
      changed = added = 0
      ::PriceList.transaction do
        @list.lock!
        raise Refused, "#{@list.reference} is #{@list.status}" unless @list.draft?
        raise Refused, "#{@list.reference} takes effect on #{@list.effective_on.iso8601}" if @list.effective_on > @today

        now = Time.current
        items = @list.items.to_a
        changed = change_prices(items.reject(&:new_product?), now)
        added = add_products(items.select(&:new_product?), now)
        @list.update!(status: "applied", applied_at: now, applied_by: @by)
      end
      Result.new(list: @list, changed: changed, added: added, repriced: reprice)
    end

    private

    # Existing products whose price differs from the list's: one upsert keyed by SKU.
    def change_prices(items, now)
      products = Product.where(id: items.map(&:product_id)).index_by(&:id)
      moves = items.filter_map do |item|
        product = products[item.product_id]
        next unless product && (product.price_cents != item.price_cents || !product.active)

        [product, item]
      end
      return 0 if moves.empty?

      rows = moves.map do |product, item|
        { sku: product.sku, title: product.title, unit: product.unit, price_cents: item.price_cents, active: true,
          created_at: product.created_at, updated_at: now }
      end
      Product.upsert_all(rows, unique_by: :sku, update_only: %i[price_cents active updated_at], record_timestamps: false)
      AuditEvent.record_all!(moves.map do |product, item|
        changed = { "updated_at" => now }
        changed["price_cents"] = item.price_cents if product.price_cents != item.price_cents
        changed["active"] = true unless product.active
        { subject_table: "products", subject_id: product.id, action: "update", actor: @by, changed: changed.as_json, occurred_at: now }
      end)
      moves.size
    end

    # New products: one insert, then the list's items point at them.
    def add_products(items, now)
      return 0 if items.empty?

      rows = items.map do |item|
        { sku: item.sku, title: item.title, unit: item.unit, price_cents: item.price_cents, active: true, created_at: now, updated_at: now }
      end
      ids = Product.insert_all(rows, unique_by: :sku, returning: %i[id sku]).rows.to_h { |id, sku| [sku, id] }
      inserted = Product.where(id: ids.values).index_by(&:sku)
      AuditEvent.record_all!(inserted.values.map do |product|
        { subject_table: "products", subject_id: product.id, action: "insert", actor: @by,
          changed: product.attributes.as_json, occurred_at: now }
      end)
      items.each { |item| item.update!(product_id: ids[item.sku]) if ids[item.sku] }
      ids.size
    end

    # Draft orders holding a product whose price the list changed are repriced by the worker.
    def reprice
      product_ids = @list.items.where.not(product_id: nil).pluck(:product_id)
      ids = Order.where(status: "draft").joins(:order_lines).where(order_lines: { product_id: product_ids }).distinct.pluck(:id)
      ids.each { |id| RepriceOrderJob.enqueue(order_id: id) }
      ids.size
    end
  end
end

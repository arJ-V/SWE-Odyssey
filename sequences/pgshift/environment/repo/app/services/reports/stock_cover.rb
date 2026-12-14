module Reports
  # The warehouse's stock cover: for each stocked product, cases on hand, reserved and free; what the
  # waves picked, what came in and what was written off over the last `weeks`; and how many weeks the
  # free cases last at that rate of picking. The products with the least cover come first.
  class StockCover < Report
    def initialize(weeks: 4, on: Date.current)
      super()
      raise Invalid.new("weeks", "weeks must be between 1 and 26") unless (1..26).cover?(weeks.to_i)

      @weeks = weeks.to_i
      @on = on
    end

    private

    def params = { weeks: @weeks, on: @on.iso8601 }

    def figures
      window = (@on - (@weeks * 7)).beginning_of_day...(@on + 1).beginning_of_day
      moved = StockMovement.where(occurred_at: window).group(:product_id, :kind).sum(:quantity)
      received = StockMovement.where(kind: "receipt").group(:product_id).maximum(:occurred_at)
      bins = StockBin.pluck(:product_id, :bin).to_h
      rows = StockLevel.joins(:product).order("products.sku")
                       .pluck(:product_id, "products.sku", "products.title", :on_hand, :reserved).map do |id, sku, title, on_hand, reserved|
        picked = -moved.fetch([id, "pick"], 0)
        weekly = (picked / @weeks.to_f).round(1)
        free = on_hand - reserved
        { product_id: id, sku: sku, title: title, bin: bins[id], on_hand: on_hand, reserved: reserved, free: free,
          picked: picked, received: moved.fetch([id, "receipt"], 0), written_off: -moved.fetch([id, "write_off"], 0),
          counted: moved.fetch([id, "count"], 0), weekly_picked: weekly, weeks_cover: (weekly.positive? ? (free / weekly).round(1) : nil),
          last_receipt_at: received[id] }
      end
      rows.sort_by! { |r| [r[:weeks_cover] || Float::INFINITY, r[:sku]] }
      { products: rows, totals: { products: rows.size, on_hand: rows.sum { _1[:on_hand] }, reserved: rows.sum { _1[:reserved] },
                                  picked: rows.sum { _1[:picked] }, received: rows.sum { _1[:received] } } }
    end

    def table
      [%w[sku title bin on_hand reserved free picked received written_off counted weekly_picked weeks_cover last_receipt_at],
       @data[:products].map do |r|
         [r[:sku], r[:title], r[:bin], r[:on_hand], r[:reserved], r[:free], r[:picked], r[:received], r[:written_off], r[:counted],
          r[:weekly_picked], r[:weeks_cover], r[:last_receipt_at]&.utc&.iso8601]
       end]
    end
  end
end

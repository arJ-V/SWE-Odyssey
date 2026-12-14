module Warehouse
  # The buying team's replenishment list: stocked products whose free cases (on hand less reserved) are
  # at or below their bin's reorder level, or that will run out within LEAD_DAYS at the rate the waves
  # picked them over the last WINDOW_DAYS, with how many cases to order (the bin's reorder quantity, or
  # enough for COVER_DAYS when that is more).
  class Replenishment
    WINDOW_DAYS = 28
    LEAD_DAYS = 5
    COVER_DAYS = 21

    Line = Struct.new(:product_id, :sku, :title, :bin, :on_hand, :reserved, :available, :reorder_level, :daily_cases,
                      :days_left, :order_cases, :reason, keyword_init: true) do
      def as_json(*) = to_h
    end

    def self.call(...) = new(...).call

    def initialize(today: Date.current)
      @today = today
    end

    # Every stocked product that needs ordering, the most urgent first.
    def call
      levels.filter_map { |level| line(level) }.sort_by { |l| [l.days_left || Float::INFINITY, l.sku] }
    end

    # Cases picked per day over the window, by product.
    def daily_rates
      @daily_rates ||= StockMovement.where(kind: "pick", occurred_at: window)
                                    .group(:product_id).sum(:quantity)
                                    .transform_values { |cases| (-cases / WINDOW_DAYS.to_f).round(2) }
    end

    private

    def window = (@today - WINDOW_DAYS).beginning_of_day...@today.beginning_of_day

    def levels
      StockLevel.includes(:product).order(:product_id).to_a.tap do |all|
        @bins = StockBin.where(product_id: all.map(&:product_id)).index_by(&:product_id)
      end
    end

    def line(level)
      bin = @bins[level.product_id]
      rate = daily_rates.fetch(level.product_id, 0.0)
      days_left = rate.positive? ? (level.available / rate).floor : nil
      reorder_level = bin&.reorder_level || 0
      reason = if level.available <= reorder_level then "below reorder level"
               elsif days_left && days_left <= LEAD_DAYS then "runs out within #{LEAD_DAYS} days"
               end
      return unless reason

      cover = (rate * COVER_DAYS).ceil - level.available
      Line.new(product_id: level.product_id, sku: level.product.sku, title: level.product.title, bin: bin&.bin,
               on_hand: level.on_hand, reserved: level.reserved, available: level.available, reorder_level: reorder_level,
               daily_cases: rate, days_left: days_left, order_cases: [bin&.reorder_cases || 0, cover, 1].max, reason: reason)
    end
  end
end

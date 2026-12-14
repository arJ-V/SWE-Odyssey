module Warehouse
  # Plans a region's pick waves for a day (ADR 0009): every submitted order of the region placed before
  # the cut-off, not yet in a wave, of a customer whose supply is not stopped (on hold, ADR 0008). Orders
  # are taken oldest first and split into waves of at most MAX_CASES cases, never splitting an order,
  # so a wave is what one picking team clears in a morning.
  #
  # Two planners of one region (the 05:30 schedule and a supervisor's button) would wave the same orders
  # twice, so planning a region holds the house lock `waves:<region>` (Crateline::Locks) from the read of
  # the unwaved orders to the commit of the waves.
  class WavePlanner
    MAX_CASES = 1_200
    MAX_ORDERS = 60

    Plan = Struct.new(:region, :pick_on, :cutoff_at, :waves, :held, :skipped, keyword_init: true) do
      def orders = waves.sum(&:orders_count)

      def as_json(*)
        { region: region, pick_on: pick_on.iso8601, cutoff_at: cutoff_at, waves: waves.map(&:as_staff_json),
          held_orders: held, skipped_orders: skipped }
      end
    end

    def self.call(...) = new(...).call

    def initialize(region:, pick_on: Date.current, cutoff_at: Time.current, by:, max_cases: MAX_CASES)
      raise ArgumentError, "unknown region #{region.inspect}" unless Customer::REGIONS.include?(region)

      @region = region
      @pick_on = pick_on
      @cutoff_at = cutoff_at
      @by = by
      @max_cases = max_cases
    end

    def call
      Crateline::Locks.with_lock("waves:#{@region}") do
        ApplicationRecord.transaction do
          orders = candidates.to_a
          held, ready = orders.partition { |o| o.customer.status == "on_hold" }
          batches = batch(ready)
          waves = batches.map { |batch| create_wave(batch) }
          Plan.new(region: @region, pick_on: @pick_on, cutoff_at: @cutoff_at, waves: waves,
                   held: held.map { |o| summary(o) }, skipped: skipped(ready, batches))
        end
      end
    end

    # Submitted orders of the region before the cut-off with no line in a wave (a cancelled wave gives its
    # lines back, so its orders are candidates again).
    def candidates
      Order.joins(:customer).includes(:customer, order_lines: :product)
           .where(status: "submitted", customers: { region: @region })
           .where(submitted_at: ..@cutoff_at)
           .where.not(id: WaveLine.select(:order_id))
           .order(:submitted_at, :id)
    end

    private

    # Oldest first; an order too big for any wave on its own still gets a wave of its own.
    def batch(orders)
      batches = []
      current = []
      cases = 0
      orders.each do |order|
        size = order.order_lines.sum(&:quantity)
        if current.any? && (cases + size > @max_cases || current.size >= MAX_ORDERS)
          batches << current
          current = []
          cases = 0
        end
        current << order
        cases += size
      end
      batches << current if current.any?
      batches
    end

    def create_wave(orders)
      lines = orders.flat_map(&:order_lines)
      wave = PickWave.create!(reference: PickWave.next_reference(@region, @pick_on), region: @region, status: "planned",
                              pick_on: @pick_on, cutoff_at: @cutoff_at, planned_by: @by, orders_count: orders.size,
                              lines_count: lines.size, cases_count: lines.sum(&:quantity))
      now = Time.current
      WaveLine.insert_all!(lines.map do |l|
        { pick_wave_id: wave.id, order_id: l.order_id, order_line_id: l.id, product_id: l.product_id, quantity: l.quantity,
          created_at: now, updated_at: now }
      end)
      wave
    end

    def summary(order)
      { order_id: order.id, reference: order.reference, account_code: order.customer.account_code,
        submitted_at: order.submitted_at }
    end

    def skipped(ready, batches) = (ready - batches.flatten).map { |o| summary(o) }
  end
end

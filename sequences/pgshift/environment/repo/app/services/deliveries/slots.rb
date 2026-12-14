# Books submitted orders onto van runs (shifts 0042-0044, docs/runbooks/delivery-slots.md). An order goes on
# the first active run to its customer's region, within two weeks, whose cut-off it makes and which has room
# that day. The depot is the one serving the region on the delivery day (DepotRegion), so a region moved to
# another depot books onto the new depot's runs from the move on.
module Deliveries
  class Slots
    HORIZON_DAYS = 14

    class NoSlot < StandardError; end

    # The slot and day for an order of `region` submitted at `at`.
    def self.next_slot(region, at: Time.current)
      new(region).next_slot(at)
    end

    # Books `order` (idempotent: an order with a live booking keeps it).
    def self.book!(order, by:, at: Time.current)
      SlotBooking.transaction do
        existing = SlotBooking.live.find_by(order_id: order.id)
        return existing if existing

        slot, day = next_slot(order.customer.region, at: at)
        SlotBooking.create!(order: order, delivery_slot: slot, deliver_on: day, booked_by: by)
      end
    end

    # Cancels `booking` and books its order again from `at` (a van off the road, a missed cut-off).
    def self.rebook!(booking, by:, at: Time.current)
      SlotBooking.transaction do
        booking.cancel!(by: by, at: at)
        book!(booking.order, by: by, at: at)
      end
    end

    # Books every submitted order that has no live booking. Returns [booked, unbooked] with the reason.
    def self.book_submitted!(by:, at: Time.current)
      booked = []
      unbooked = []
      Order.where(status: "submitted").where.not(id: SlotBooking.live.select(:order_id)).includes(:customer).order(:submitted_at, :id).each do |order|
        booked << book!(order, by: by, at: order.submitted_at || at)
      rescue NoSlot => e
        unbooked << [order, e.message]
      end
      [booked, unbooked]
    end

    def initialize(region)
      @region = region
    end

    def next_slot(at)
      (0..HORIZON_DAYS).each do |offset|
        day = at.to_date + offset
        serving = DepotRegion.for(@region, on: day)
        next unless serving

        candidates(serving.depot_id, day).each do |slot|
          next if slot.cutoff_on(day) <= at || slot.full_on?(day)

          return [slot, day]
        end
      end
      raise NoSlot, "no run to #{@region} with room in the next #{HORIZON_DAYS} days"
    end

    private

    def candidates(depot_id, day)
      @slots ||= DeliverySlot.active.where(region: @region).order(:departs_time).to_a
      @slots.select { |s| s.depot_id == depot_id && s.weekday == day.wday }
    end
  end
end

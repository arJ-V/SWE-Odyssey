# A depot's drivers' manifest for one day: each run, its drops in booking order, and the cases per drop.
# Printed the evening before (`bin/rails deliveries:manifest[MAIN,2026-12-02]`). Reads the primary: it is
# printed straight after the evening's bookings.
module Deliveries
  class Manifest
    Drop = Struct.new(:reference, :account_code, :postcode, :cases, keyword_init: true)
    Run = Struct.new(:slot, :drops, keyword_init: true) do
      def cases = drops.sum(&:cases)
    end

    def initialize(depot, on:)
      @depot = depot
      @on = on
    end

    def runs
      @runs ||= DeliverySlot.where(depot_id: @depot.id, weekday: @on.wday).order(:departs_time, :region).map do |slot|
        bookings = slot.slot_bookings.live.where(deliver_on: @on).includes(order: %i[customer order_lines]).order(:id)
        Run.new(slot: slot, drops: bookings.map { |b| drop(b.order) })
      end
    end

    def text
      lines = ["#{@depot.name} (#{@depot.code}): runs for #{@on.strftime('%A %-d %B %Y')}"]
      runs.each do |run|
        lines << ""
        lines << "#{run.slot.region.capitalize}, departs #{run.slot.departs_time}: #{run.drops.size} drop(s) of #{run.slot.capacity}, #{run.cases} case(s)"
        run.drops.each_with_index do |d, i|
          lines << format("  %2d. %-10s %-10s %4d case(s)", i + 1, d.reference, d.account_code, d.cases)
        end
      end
      lines.join("\n") + "\n"
    end

    private

    def drop(order)
      Drop.new(reference: order.reference, account_code: order.customer.account_code, postcode: nil,
               cases: order.order_lines.sum(&:quantity))
    end
  end
end

module Warehouse
  # A pick wave's life after planning (ADR 0009, PickWave): release, picks recorded, dispatch, or cancel.
  # Each step changes the wave and its orders together, in one transaction, under the wave's house lock
  # (`wave:<id>`), so a supervisor's double click or two handhelds cannot release or pick a wave twice.
  #
  # Orders move by their own `update!` (orders are audited: each change is in the trail with the
  # actor). Stock moves through Warehouse::StockLedger; neither waves nor stock are audited.
  module Waves
    class Refused < StandardError; end

    module_function

    # planned -> released: the sheet goes to the pickers and the wave's orders become `picking`. An order
    # cancelled since planning is dropped from the wave rather than picked.
    def release!(wave, by:, at: Time.current)
      locked(wave, "planned") do
        dropped = drop_cancelled(wave)
        Order.where(id: wave.wave_lines.select(:order_id)).where(status: "submitted").order(:id).each do |order|
          order.update!(status: "picking")
        end
        wave.update!(status: "released", released_at: at, released_by: by)
        dropped
      end
    end

    # Records what was picked: `picks` is { wave_line_id => [picked_quantity, short_reason] }. Lines may
    # be recorded over several calls (each handheld sends its own); when the last line is in, the wave
    # is `picked` and its stock moves: on hand down by what was picked, the reservation of every
    # ordered case given back (a short line's remainder is not owed any more; ADR 0009).
    def record_picks!(wave, picks, by:, at: Time.current)
      locked(wave, "released") do
        lines = wave.wave_lines.where(id: picks.keys).index_by(&:id)
        unknown = picks.keys.map(&:to_i) - lines.keys
        raise Refused, "lines #{unknown.join(', ')} are not in wave #{wave.reference}" if unknown.any?

        picks.each do |id, (quantity, reason)|
          line = lines.fetch(id.to_i)
          line.update!(picked_quantity: quantity, short_reason: (reason.presence if quantity.to_i < line.quantity))
        end
        finish_picking(wave, by, at) unless wave.wave_lines.unpicked.exists?
        wave
      end
    end

    # picked -> dispatched: the vans have left; every order of the wave is `shipped`.
    def dispatch!(wave, by:, at: Time.current)
      locked(wave, "picked") do
        Order.where(id: wave.wave_lines.select(:order_id)).where(status: "picking").order(:id).each do |order|
          order.update!(status: "shipped")
        end
        wave.update!(status: "dispatched", dispatched_at: at, dispatched_by: by)
      end
    end

    # planned -> cancelled: the wave's lines are given back, so its orders go into the next plan.
    def cancel!(wave, by:)
      locked(wave, "planned") do
        wave.wave_lines.delete_all
        wave.update!(status: "cancelled", orders_count: 0, lines_count: 0, cases_count: 0)
        Rails.logger.info("wave #{wave.reference} cancelled by #{by}")
        wave
      end
    end

    def locked(wave, from)
      Crateline::Locks.with_lock("wave:#{wave.id}") do
        ApplicationRecord.transaction do
          wave.reload
          raise Refused, "wave #{wave.reference} is #{wave.status}, not #{from}" unless wave.status == from

          yield
        end
      end
    end

    def drop_cancelled(wave)
      gone = Order.where(id: wave.wave_lines.select(:order_id)).where(status: "cancelled").pluck(:id)
      return [] if gone.empty?

      wave.wave_lines.where(order_id: gone).delete_all
      lines = wave.wave_lines.reload
      wave.update!(orders_count: lines.map(&:order_id).uniq.size, lines_count: lines.size, cases_count: lines.sum(&:quantity))
      gone
    end

    def finish_picking(wave, by, at)
      lines = wave.wave_lines.reload
      stocked = StockLevel.where(product_id: lines.map(&:product_id).uniq).pluck(:product_id).to_set
      lines.select { |l| stocked.include?(l.product_id) }.group_by(&:product_id).sort.each do |product_id, group|
        picked = group.sum(&:picked_quantity)
        StockLedger.picked!(product_id, picked: picked, ordered: group.sum(&:quantity), wave: wave, by: by, at: at)
      end
      wave.update!(status: "picked", picked_at: at, picked_by: by)
    end
  end
end

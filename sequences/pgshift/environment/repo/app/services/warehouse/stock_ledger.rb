module Warehouse
  # The one way stock changes (ADR 0009): each change is a StockMovement, and the product's stock_levels
  # row moves by the same cases in the same transaction (`update_all`, so two changes at once add up
  # rather than overwrite). Only stocked products (a stock_levels row) have movements.
  #
  # Reservations are Warehouse::Reservations' business; picking is the one change that touches both
  # figures, since a picked order no longer holds its cases (`picked!`).
  module StockLedger
    class NotStocked < StandardError; end
    class Refused < StandardError; end

    module_function

    # A supplier's delivery booked in.
    def receive!(product_id, cases:, delivery_note:, by:, at: Time.current, note: nil)
      raise Refused, "a delivery must bring at least one case" unless cases.to_i.positive?

      move!(product_id, kind: "receipt", quantity: cases.to_i, reference: delivery_note, note: note, by: by, at: at)
    end

    # Cases sent back by a store in good condition.
    def returned!(product_id, cases:, reference:, by:, at: Time.current, note: nil)
      raise Refused, "a return must bring at least one case" unless cases.to_i.positive?

      move!(product_id, kind: "return", quantity: cases.to_i, reference: reference, note: note, by: by, at: at)
    end

    # Damaged or out-of-date cases taken out; never more than are on hand and not reserved.
    def write_off!(product_id, cases:, reason:, by:, at: Time.current)
      raise Refused, "say why the cases are written off" if reason.blank?

      level = level!(product_id)
      raise Refused, "only #{level.available} case(s) of #{level.product.sku} are free to write off" if cases.to_i > level.available

      move!(product_id, kind: "write_off", quantity: -cases.to_i, note: reason, by: by, at: at)
    end

    # A supervisor's correction by hand: on hand becomes `on_hand`.
    def set_on_hand!(product_id, on_hand:, reason:, by:, at: Time.current)
      raise Refused, "say why the stock is corrected" if reason.blank?
      raise Refused, "on hand cannot be negative" if on_hand.to_i.negative?

      delta = on_hand.to_i - level!(product_id).on_hand
      return nil if delta.zero?

      move!(product_id, kind: "adjust", quantity: delta, note: reason, by: by, at: at)
    end

    # A stock count's correction (Warehouse::StockFileImport).
    def counted!(product_id, delta:, file:, by:, at: Time.current)
      move!(product_id, kind: "count", quantity: delta, reference: file.source_file, stock_file: file, by: by, at: at)
    end

    # A wave's picks of one product: on hand down by the cases picked, the reservation down by the cases
    # ordered (a short pick owes nothing more).
    def picked!(product_id, picked:, ordered:, wave:, by:, at: Time.current)
      ApplicationRecord.transaction do
        movement = (move!(product_id, kind: "pick", quantity: -picked, reference: wave.reference, wave: wave, by: by, at: at) if picked.positive?)
        StockLevel.where(product_id: product_id)
                  .update_all(["reserved = greatest(reserved - ?, 0), updated_at = now()", ordered])
        movement
      end
    end

    def move!(product_id, kind:, quantity:, by:, at:, reference: nil, note: nil, wave: nil, stock_file: nil)
      ApplicationRecord.transaction do
        level!(product_id)
        movement = StockMovement.create!(product_id: product_id, kind: kind, quantity: quantity, reference: reference, note: note,
                                         pick_wave: wave, stock_file: stock_file, recorded_by: by, occurred_at: at)
        moved = StockLevel.where(product_id: product_id).where("on_hand + ? >= 0", quantity)
                          .update_all(["on_hand = on_hand + ?, updated_at = now()", quantity])
        raise Refused, "stock of product #{product_id} would go below zero" if moved.zero?

        movement
      end
    end

    def level!(product_id)
      StockLevel.includes(:product).find_by(product_id: product_id) or
        raise NotStocked, "product #{product_id} is not stocked (no stock level)"
    end
  end
end

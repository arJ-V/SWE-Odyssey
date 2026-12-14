# Helpers for the warehouse and report tests: stocked products with bins, submitted orders, and a wave
# taken through its steps.
require "tempfile"

module WarehouseHelpers
  def product(n = 0) = Product.order(:id).offset(n).first

  # Makes `product` a stocked product with `on_hand` cases (and a bin when given).
  def stock!(product, on_hand:, reserved: 0, bin: nil, sequence: nil, reorder_level: 0, reorder_cases: 0)
    StockLevel.where(product_id: product.id).delete_all
    StockLevel.create!(product: product, on_hand: on_hand, reserved: reserved)
    if bin
      StockBin.where(product_id: product.id).delete_all
      StockBin.create!(product: product, bin: bin, pick_sequence: sequence || 10, reorder_level: reorder_level, reorder_cases: reorder_cases)
    end
    StockLevel.find(product.id)
  end

  # A submitted order of `account_code` with lines of the first `lines` products, 2 cases each.
  def submitted_order(account_code: "ALD-0001", lines: 2, at: 1.hour.ago)
    make_order(account_code: account_code, status: "submitted", lines: lines, issued_at: at)
  end

  def plan_wave(region: "north", by: "key:1", **opts)
    plan = Warehouse::WavePlanner.call(region: region, pick_on: Date.current, cutoff_at: Time.current, by: by, **opts)
    plan.waves.last
  end

  # Picks every line of `wave` in full, except `short` ({wave_line_id => [picked, reason]}).
  def pick_all!(wave, short: {}, by: "key:1")
    picks = wave.wave_lines.reload.to_h { |l| [l.id, short.fetch(l.id, [l.quantity, nil])] }
    Warehouse::Waves.record_picks!(wave, picks, by: by)
  end

  def count_file(*rows, name: "stock-count")
    file = Tempfile.new([name, ".csv"])
    file.write((["sku,counted,bin"] + rows).join("\n") + "\n")
    file.close
    (@count_files ||= []) << file
    file.path
  end
end

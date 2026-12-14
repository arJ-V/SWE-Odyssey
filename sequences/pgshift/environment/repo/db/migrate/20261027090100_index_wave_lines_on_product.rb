# Pick performance and product sales by wave read wave lines by product (GET /reports/pick_performance,
# Warehouse::Replenishment). wave_lines had no index on product_id: the planner's lookups are by wave and by
# order line.
class IndexWaveLinesOnProduct < Shift::SafeMigration
  shift "0041-wave-line-products"
  phase :expand
  disable_ddl_transaction!

  def up
    add_index_concurrently :wave_lines, :product_id, name: "index_wave_lines_on_product_id"
  end
end

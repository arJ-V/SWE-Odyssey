# A count's corrections, found by their file (GET /staff/stock/files/:id) without reading every movement
# (shift 0036-stock-files). Built concurrently: stock_movements takes a row per pick all day.
class IndexStockMovementsOnStockFile < Shift::SafeMigration
  shift "0036-stock-files"
  phase :expand
  disable_ddl_transaction!

  def up
    add_index_concurrently :stock_movements, :stock_file_id, name: "index_stock_movements_on_stock_file_id",
                                                             where: "stock_file_id IS NOT NULL"
  end
end

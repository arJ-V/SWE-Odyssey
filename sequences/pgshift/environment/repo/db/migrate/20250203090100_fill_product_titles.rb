class FillProductTitles < Shift::SafeMigration
  shift "0012-product-title"
  phase :backfill
  disable_ddl_transaction!

  def up
    backfill_in_batches :products, set: "title = name", where: "title IS DISTINCT FROM name"
  end
end

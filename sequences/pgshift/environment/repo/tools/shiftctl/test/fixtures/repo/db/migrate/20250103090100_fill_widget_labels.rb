class FillWidgetLabels < Shift::SafeMigration
  shift "0103-widget-label"
  phase :backfill
  disable_ddl_transaction!

  def up
    backfill_in_batches :widgets, set: "label = name", where: "label IS DISTINCT FROM name", batch: 500
  end
end

class ContractWidgetName < Shift::SafeMigration
  shift "0103-widget-label"
  phase :contract

  def up
    drop_sync :widgets, from: :name, to: :label
    remove_column :widgets, :name
    change_column_null :widgets, :label, false
  end
end

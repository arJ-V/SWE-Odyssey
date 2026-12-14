class IndexWidgetsOnName < Shift::SafeMigration
  shift "0102-widget-names"
  phase :expand
  disable_ddl_transaction!

  def up
    add_index_concurrently :widgets, :name, name: "index_widgets_on_name"
  end

  def down
    remove_index :widgets, name: "index_widgets_on_name"
  end
end

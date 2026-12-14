class LockAndMystery < Shift::SafeMigration
  shift "0106-odd-sql"
  phase :expand

  def up
    execute "LOCK TABLE widgets IN SHARE ROW EXCLUSIVE MODE"
    execute "CLUSTER widgets USING index_widgets_on_name"
    rename_index :widgets, "index_widgets_on_name", "index_widgets_on_label"
  end
end

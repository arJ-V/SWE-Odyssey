# The expand of renaming widgets.name to label: both columns, kept equal.
class AddLabelToWidgets < Shift::SafeMigration
  shift "0103-widget-label"
  phase :expand

  def up
    add_column :widgets, :label, :string
    sync_columns :widgets, from: :name, to: :label
    add_column :widgets, :token, :uuid, default: -> { "gen_random_uuid()" }
  end
end

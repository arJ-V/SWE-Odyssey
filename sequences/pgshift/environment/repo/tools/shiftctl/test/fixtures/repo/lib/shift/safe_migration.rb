module Shift
  class SafeMigration < ActiveRecord::Migration[8.0]
    STEP_METHODS = %i[
      create_table drop_table add_column remove_column rename_column change_column change_column_null
      add_index remove_index rename_index add_check_constraint remove_check_constraint add_foreign_key
      execute
    ].freeze
  end
end

class CreateBins < Shift::SafeMigration
  shift "0101-bins"
  phase :expand

  def change
    create_table :bins do |t|
      t.references :widget, null: false, foreign_key: true
      t.string :code, null: false
    end
    add_index :bins, :code, unique: true
    add_column :widgets, :bin_count, :integer, null: false, default: 0
  end
end

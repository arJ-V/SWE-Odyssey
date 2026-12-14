# The warehouse's stock count files (shift 0036-stock-files): each import of a count, by file and digest,
# so the same file is never applied twice, with what it found. The corrections it makes are stock
# movements of kind `count`, which name their file.
class CreateStockFiles < Shift::SafeMigration
  shift "0036-stock-files"
  phase :expand

  def change
    create_table :stock_files do |t|
      t.string :source_file, null: false
      t.string :source_digest, null: false
      t.date :counted_on, null: false
      t.string :status, null: false, default: "applied"
      t.integer :rows_count, null: false, default: 0
      t.integer :corrections_count, null: false, default: 0
      t.integer :net_cases, null: false, default: 0
      t.jsonb :problems, null: false, default: []
      t.string :imported_by, null: false
      t.timestamps
    end
    add_index :stock_files, :source_digest, unique: true
    add_column :stock_movements, :stock_file_id, :bigint
  end
end

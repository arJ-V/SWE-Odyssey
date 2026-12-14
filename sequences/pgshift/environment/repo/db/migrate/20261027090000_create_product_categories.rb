# Product categories (shift 0040-product-categories): the catalogue's aisles ("Dry goods", "Dairy and eggs",
# ...) and their sub-aisles, so the price list, the reports and partners' catalogues can group products. A
# product is in at most one category; a product in none is listed under "Uncategorised".
class CreateProductCategories < Shift::SafeMigration
  shift "0040-product-categories"
  phase :expand

  def change
    create_table :product_categories do |t|
      t.string :code, null: false
      t.string :name, null: false
      t.references :parent, foreign_key: { to_table: :product_categories }, index: true
      t.integer :position, null: false, default: 0
      t.boolean :active, null: false, default: true
      t.timestamps
    end
    add_index :product_categories, :code, unique: true

    # The category index is built later, concurrently, by shift 0046 (the catalogue was assigned first).
    create_table :product_category_items do |t|
      t.references :product, null: false, foreign_key: true, index: { unique: true }
      t.references :product_category, null: false, foreign_key: true, index: false
      t.string :assigned_by, null: false
      t.timestamps
    end
  end
end

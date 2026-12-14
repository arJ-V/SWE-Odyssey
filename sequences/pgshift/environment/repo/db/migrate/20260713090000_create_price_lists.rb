# Price lists (shift 0031-price-lists): the buying team's price file is imported as a draft list
# (Imports::PriceList), checked in the staff console, then applied on its effective date
# (Imports::PriceListApply), which changes products' prices and adds the new products.
class CreatePriceLists < Shift::SafeMigration
  shift "0031-price-lists"
  phase :expand

  def change
    create_table :price_lists do |t|
      t.string :reference, null: false, index: { unique: true }
      t.date :effective_on, null: false
      t.string :status, null: false, default: "draft"
      t.string :source_file, null: false
      t.string :source_digest, null: false, index: { unique: true }
      t.integer :items_count, null: false, default: 0
      t.integer :new_products_count, null: false, default: 0
      t.string :uploaded_by, null: false
      t.datetime :applied_at
      t.string :applied_by
      t.timestamps
    end
    create_table :price_list_items do |t|
      t.references :price_list, null: false, foreign_key: true, index: false
      t.string :sku, null: false
      t.bigint :product_id
      t.string :title
      t.string :unit
      t.integer :price_cents, null: false
      t.integer :previous_cents
      t.timestamps
    end
    add_index :price_list_items, %i[price_list_id sku], unique: true
  end
end

# Products by category (shift 0046-category-index): the price list and partners' catalogue filter by
# category once every product had one (0040). Built concurrently: the catalogue is read all day.
class IndexCategoryItems < Shift::SafeMigration
  shift "0046-category-index"
  phase :expand
  disable_ddl_transaction!

  def up
    add_index_concurrently :product_category_items, %i[product_category_id product_id], name: "index_product_category_items_by_category"
  end
end

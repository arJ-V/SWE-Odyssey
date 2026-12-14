# A product's place in the catalogue (shift 0040): one category per product.
class ProductCategoryItem < ApplicationRecord
  belongs_to :product
  belongs_to :product_category

  validates :product_id, uniqueness: true
  validates :assigned_by, presence: true
end

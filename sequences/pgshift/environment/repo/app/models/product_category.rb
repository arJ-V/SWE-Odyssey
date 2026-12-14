# A catalogue aisle (shift 0040-product-categories): "dry-goods", or a sub-aisle such as "dry-goods-rice"
# under it. Categories are catalogue bookkeeping, not business records: they are not audited.
class ProductCategory < ApplicationRecord
  CODE = /\A[a-z0-9]+(-[a-z0-9]+)*\z/

  belongs_to :parent, class_name: "ProductCategory", optional: true, inverse_of: :children
  has_many :children, -> { order(:position, :name) }, class_name: "ProductCategory", foreign_key: :parent_id,
                                                        inverse_of: :parent, dependent: :restrict_with_error
  has_many :items, class_name: "ProductCategoryItem", dependent: :restrict_with_error
  has_many :products, through: :items

  validates :code, presence: true, uniqueness: true, format: { with: CODE, message: "must be lower-case words joined by -" }
  validates :name, presence: true
  validate :parent_is_a_top_level_category

  scope :active, -> { where(active: true) }
  scope :top_level, -> { where(parent_id: nil).order(:position, :name) }

  # "Dry goods / Rice", for lists and CSV.
  def path = parent ? "#{parent.name} / #{name}" : name

  # Category ids of `product_ids` by product (no entry: uncategorised).
  def self.of(product_ids)
    ProductCategoryItem.where(product_id: product_ids).pluck(:product_id, :product_category_id).to_h
  end

  private

  # Two levels only: an aisle and its sub-aisles.
  def parent_is_a_top_level_category
    errors.add(:parent, "must be a top-level category") if parent&.parent_id
    errors.add(:parent, "cannot be the category itself") if parent_id && parent_id == id
  end
end

# What we sell, by the case or sack. Audited by the app (db/audited_tables.yml).
class Product < ApplicationRecord
  include Auditable

  has_many :order_lines, dependent: :restrict_with_error
  has_one :stock_level, dependent: :restrict_with_error
  has_one :stock_bin, dependent: :destroy
  has_many :stock_movements, dependent: :restrict_with_error

  validates :sku, presence: true, uniqueness: true, format: { with: /\ASKU-\d{5}\z/ }
  validates :title, :unit, presence: true
  validates :price_cents, numericality: { only_integer: true, greater_than: 0 }

  scope :active, -> { where(active: true) }
end

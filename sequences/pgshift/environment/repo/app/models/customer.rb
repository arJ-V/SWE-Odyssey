# A store that orders from us. `name` is its trading name (what it is called on orders, invoices and
# statements); `legal_name` is the company that is invoiced.
class Customer < ApplicationRecord
  REGIONS = %w[north south east west].freeze
  STATUSES = %w[active on_hold closed].freeze

  has_many :orders, dependent: :restrict_with_error
  has_many :invoices, dependent: :restrict_with_error
  has_many :api_keys, dependent: :destroy
  has_many :feature_flags, dependent: :delete_all
  has_many :payments, dependent: :restrict_with_error
  has_one :balance, class_name: "CustomerBalance", dependent: :delete

  validates :account_code, presence: true, uniqueness: true, format: { with: /\A[A-Z]{3}-\d{4}\z/ }
  validates :name, :legal_name, presence: true, length: { maximum: 200 }
  validates :email, presence: true, format: { with: /\A[^@\s]+@[^@\s]+\z/ }
  validates :region, inclusion: { in: REGIONS }
  validates :status, inclusion: { in: STATUSES }
  validates :contact_name, length: { maximum: 120 }
  validates :contact_phone, format: { with: /\A\+?[0-9 ()-]{6,24}\z/ }, allow_blank: true
  validates :credit_limit_cents, numericality: { only_integer: true, greater_than_or_equal_to: 0 }

  def active? = status == "active"
end

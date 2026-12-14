# An API key: a customer's (ck_...) or staff's (sk_...). Only the token's sha256 is stored.
class ApiKey < ApplicationRecord
  KINDS = %w[customer staff].freeze

  belongs_to :customer, optional: true

  validates :token_digest, presence: true, uniqueness: true
  validates :kind, inclusion: { in: KINDS }
  validates :label, presence: true, uniqueness: true
  validates :customer, presence: true, if: -> { kind == "customer" }

  def staff? = kind == "staff"
end

# One flag for one customer (ADR 0006). Read through Crateline::Flags.enabled?.
class FeatureFlag < ApplicationRecord
  belongs_to :customer

  validates :name, presence: true, uniqueness: { scope: :customer_id }
end

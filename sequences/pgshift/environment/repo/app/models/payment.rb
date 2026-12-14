# A payment received from a customer, from the bank's daily file (Credit::PaymentImport, ADR 0008).
# `bank_reference` is the bank's own id for the credit and makes an import idempotent.
class Payment < ApplicationRecord
  belongs_to :customer
  belongs_to :invoice, optional: true

  validates :amount_cents, numericality: { only_integer: true, greater_than: 0 }
  validates :bank_reference, presence: true, uniqueness: true
  validates :received_on, presence: true
end

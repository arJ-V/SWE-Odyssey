# A letter credit control sent a customer about its unpaid invoices (ADR 0008), with the figures it
# printed. Stages, in order:
#
#   courtesy  invoices fall due in the coming week (Credit::StatementReminders)
#   reminder  an invoice is overdue
#   final     an invoice is a month overdue; supply may stop
#   stop      two months overdue; the account is referred to credit control for a hold
#
# Credit::Dunning picks the stage; Credit::LetterPrinting sends unprinted letters to the print vendor.
class DunningLetter < ApplicationRecord
  STAGES = %w[courtesy reminder final stop].freeze
  DUNNING_STAGES = STAGES - %w[courtesy]

  belongs_to :customer

  validates :stage, inclusion: { in: STAGES }
  validates :sent_on, :sent_by, presence: true
  validates :overdue_cents, :outstanding_cents, numericality: { only_integer: true, greater_than_or_equal_to: 0 }
  validates :sent_on, uniqueness: { scope: %i[customer_id stage] }

  scope :dunning, -> { where(stage: DUNNING_STAGES) }
  scope :unprinted, -> { where(printed_at: nil) }
  scope :sent_since, ->(date) { where(sent_on: date..) }
  scope :for_customer, ->(customer_id) { where(customer_id: customer_id) }

  def self.rank(stage) = STAGES.index(stage.to_s) || -1

  def rank = self.class.rank(stage)

  def courtesy? = stage == "courtesy"

  def file_name = "#{customer.account_code}-#{sent_on.iso8601}-#{stage}.pdf"

  def as_staff_json
    { id: id, customer_id: customer_id, account_code: customer.account_code, stage: stage, sent_on: sent_on.iso8601,
      overdue_cents: overdue_cents, outstanding_cents: outstanding_cents, oldest_due_on: oldest_due_on&.iso8601,
      invoice_numbers: invoice_numbers, sent_by: sent_by, printed_at: printed_at }
  end
end

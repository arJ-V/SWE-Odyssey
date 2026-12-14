# One run of the month-end statement export (Statements::Export).
class ExportRun < ApplicationRecord
  validates :month, format: { with: /\A\d{4}-\d{2}\z/ }
  validates :status, inclusion: { in: %w[running done failed] }
end

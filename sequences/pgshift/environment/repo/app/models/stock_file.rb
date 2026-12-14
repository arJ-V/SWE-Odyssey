# A stock count file the warehouse imported (Warehouse::StockFileImport): which file, when it was
# counted, and what it changed. The same file (by digest) is applied once. Rows the import could not
# use are kept in `problems` ([{"line", "sku", "message"}]) for the warehouse to recount.
class StockFile < ApplicationRecord
  STATUSES = %w[applied checked].freeze

  has_many :stock_movements, dependent: :restrict_with_error

  validates :source_file, :source_digest, :counted_on, :imported_by, presence: true
  validates :source_digest, uniqueness: true
  validates :status, inclusion: { in: STATUSES }

  scope :latest_first, -> { order(counted_on: :desc, id: :desc) }

  def as_staff_json
    { id: id, source_file: source_file, counted_on: counted_on.iso8601, status: status, rows: rows_count,
      corrections: corrections_count, net_cases: net_cases, problems: problems, imported_by: imported_by,
      imported_at: created_at }
  end
end

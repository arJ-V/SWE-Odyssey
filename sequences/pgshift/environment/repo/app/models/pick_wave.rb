# A pick wave (ADR 0009): one region's submitted orders up to a cut-off, picked together from one wave
# sheet. Warehouse bookkeeping, not part of the audit trail (db/audited_tables.yml does not list it).
#
#   planned     lines chosen (Warehouse::WavePlanner); orders still `submitted`; can be cancelled
#   released    the sheet is printed and the pickers are out; its orders are `picking`
#   picked      every line has a picked quantity (Warehouse::WavePicking); stock has moved
#   dispatched  the vans have left; its orders are `shipped`
#   cancelled   given up before release; its orders can join another wave
class PickWave < ApplicationRecord
  STATUSES = %w[planned released picked dispatched cancelled].freeze
  OPEN = %w[planned released picked].freeze

  has_many :wave_lines, -> { order(:id) }, dependent: :delete_all, inverse_of: :pick_wave
  has_many :orders, -> { distinct }, through: :wave_lines
  has_many :stock_movements, dependent: :restrict_with_error

  validates :reference, presence: true, uniqueness: true, format: { with: /\AW-\d{8}-[NSEW]\d{1,2}\z/ }
  validates :region, inclusion: { in: Customer::REGIONS }
  validates :status, inclusion: { in: STATUSES }
  validates :pick_on, :cutoff_at, :planned_by, presence: true
  validates :released_by, presence: true, if: :released_at
  validates :picked_by, presence: true, if: :picked_at
  validates :dispatched_by, presence: true, if: :dispatched_at

  scope :open, -> { where(status: OPEN) }
  scope :on, ->(date) { where(pick_on: date) }
  scope :for_region, ->(region) { where(region: region) }
  scope :recent, -> { order(pick_on: :desc, reference: :desc) }

  STATUSES.each { |s| define_method(:"#{s}?") { status == s } }

  # The next free reference for `region` on `date`: W-20261130-N1, W-20261130-N2, ...
  def self.next_reference(region, date)
    prefix = "W-#{date.strftime('%Y%m%d')}-#{region[0].upcase}"
    taken = where("reference LIKE ?", "#{prefix}%").pluck(:reference).map { |r| r.delete_prefix(prefix).to_i }
    "#{prefix}#{(taken.max || 0) + 1}"
  end

  def short_lines = wave_lines.select(&:short?)

  def as_staff_json
    { id: id, reference: reference, region: region, status: status, pick_on: pick_on.iso8601, cutoff_at: cutoff_at,
      orders: orders_count, lines: lines_count, cases: cases_count, planned_by: planned_by,
      released_at: released_at, released_by: released_by, picked_at: picked_at, picked_by: picked_by,
      dispatched_at: dispatched_at, dispatched_by: dispatched_by }
  end
end

# One row of the audit trail (ADR 0005), in the platform-owned schema `audit`. The app may add rows
# and read them; nobody changes or deletes one.
#
# The column `changed` would clash with Active Record's own method of that name, so the model leaves
# it out: reads select it as `changes_made` (scope with_changes), and rows are added with record!.
class AuditEvent < ApplicationRecord
  self.table_name = "audit.audit_events"
  self.ignored_columns = ["changed"]

  COLUMNS = %w[subject_table subject_id action actor changed].freeze

  scope :with_changes, -> { select(*column_names.map { |c| arel_table[c] }, arel_table[:changed].as("changes_made")) }
  scope :for_subject, ->(table, id) { with_changes.where(subject_table: table, subject_id: id).order(:id) }

  def self.record!(subject_table:, subject_id:, action:, actor:, changed:, occurred_at: nil)
    record_all!([{ subject_table: subject_table, subject_id: subject_id, action: action, actor: actor,
                   changed: changed, occurred_at: occurred_at }])
  end

  # One INSERT for many events: hashes with the COLUMNS (and occurred_at, default now()).
  def self.record_all!(events)
    return if events.empty?

    rows = events.map do |e|
      values = [e[:subject_table], e[:subject_id], e[:action], e[:actor], JSON.generate(e[:changed])].map { |v| connection.quote(v) }
      "(#{values.join(', ')}, coalesce(#{connection.quote(e[:occurred_at])}::timestamptz, now()))"
    end
    connection.execute("INSERT INTO audit.audit_events (#{COLUMNS.join(', ')}, occurred_at) VALUES #{rows.join(', ')}")
  end

  def readonly? = persisted?
end

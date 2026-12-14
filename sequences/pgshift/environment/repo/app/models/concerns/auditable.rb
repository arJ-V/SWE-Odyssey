# Audit from the app (ADR 0005), for the tables db/audited_tables.yml lists as `by: app`: one
# audit.audit_events row per created, updated or destroyed record, with the attributes that changed
# and the actor of the request or job (Crateline::Current.actor).
module Auditable
  extend ActiveSupport::Concern

  included do
    after_create { write_audit_event("insert", attributes) }
    after_update { write_audit_event("update", saved_changes.transform_values(&:last)) }
    after_destroy { write_audit_event("delete", attributes) }
  end

  private

  def write_audit_event(action, changed)
    return if changed.empty?

    AuditEvent.record!(subject_table: self.class.table_name, subject_id: id, action: action,
                       actor: Crateline::Current.actor, changed: changed.as_json)
  end
end

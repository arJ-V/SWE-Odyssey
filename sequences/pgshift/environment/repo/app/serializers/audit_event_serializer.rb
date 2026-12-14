class AuditEventSerializer
  def self.many(events) = events.map { |e| one(e) }

  def self.one(e)
    { id: e.id, subject_table: e.subject_table, subject_id: e.subject_id, action: e.action, actor: e.actor,
      changed: e.changes_made, occurred_at: e.occurred_at }
  end
end

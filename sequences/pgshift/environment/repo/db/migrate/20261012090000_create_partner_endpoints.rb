# Partner order events (shift 0037-partner-events): where a customer's point-of-sale system takes our
# order events. One endpoint per customer, with the secret its deliveries are signed with (HMAC-SHA256,
# PartnerEvents::Signature) and the event types it takes.
class CreatePartnerEndpoints < Shift::SafeMigration
  shift "0037-partner-events"
  phase :expand

  def change
    create_table :partner_endpoints do |t|
      t.references :customer, null: false, foreign_key: true, index: { unique: true }
      t.string :url, null: false
      t.string :secret, null: false
      t.string :event_types, array: true, null: false, default: []
      t.boolean :active, null: false, default: true
      t.string :paused_reason
      t.datetime :failing_since
      t.datetime :secret_rotated_at
      t.string :created_by, null: false
      t.timestamps
    end
  end
end

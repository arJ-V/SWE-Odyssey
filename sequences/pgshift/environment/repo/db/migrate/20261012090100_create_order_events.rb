# The order-events outbox (shift 0037-partner-events): one row per change partners hear about, written in
# the transaction that changes the order, with the payload as it was then. bin/partner-feed delivers
# each to its customer's endpoint, oldest first per endpoint.
class CreateOrderEvents < Shift::SafeMigration
  shift "0037-partner-events"
  phase :expand

  def change
    create_table :order_events do |t|
      t.references :order, null: false, foreign_key: true
      t.references :customer, null: false, foreign_key: true, index: false
      t.references :partner_endpoint, null: false, foreign_key: true, index: false
      t.string :event_type, null: false
      t.jsonb :payload, null: false
      t.string :state, null: false, default: "pending"
      t.integer :attempts, null: false, default: 0
      t.datetime :next_attempt_at, null: false
      t.datetime :delivered_at
      t.string :last_error
      t.string :claimed_by
      t.datetime :claimed_until
      t.timestamps
    end
    add_index :order_events, %i[partner_endpoint_id id], where: "state = 'pending'", name: "index_order_events_pending"
    add_index :order_events, %i[customer_id created_at]
  end
end

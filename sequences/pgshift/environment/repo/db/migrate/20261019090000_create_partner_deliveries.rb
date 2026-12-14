# Each attempt to deliver an order event (shift 0038-partner-deliveries): what the partner answered and
# how long it took, for the staff console's delivery log and for support calls ("we never got it").
class CreatePartnerDeliveries < Shift::SafeMigration
  shift "0038-partner-deliveries"
  phase :expand

  def change
    create_table :partner_deliveries do |t|
      t.references :order_event, null: false, foreign_key: true
      t.references :partner_endpoint, null: false, foreign_key: true, index: false
      t.integer :attempt, null: false
      t.integer :response_status
      t.integer :duration_ms, null: false
      t.string :error
      t.string :runner, null: false
      t.datetime :attempted_at, null: false
    end
    add_index :partner_deliveries, %i[partner_endpoint_id attempted_at]
  end
end

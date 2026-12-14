# The staff console's key log (shift 0039-api-key-events): every key issued, rotated or revoked, by whom
# and when. The token itself is never stored, here or anywhere; the key's row may be gone (revoked keys
# are deleted), so the log keeps its label and customer.
class CreateApiKeyEvents < Shift::SafeMigration
  shift "0039-api-key-events"
  phase :expand

  def change
    create_table :api_key_events do |t|
      t.bigint :api_key_id, null: false
      t.references :customer, foreign_key: true, index: false
      t.string :label, null: false
      t.string :kind, null: false
      t.string :action, null: false
      t.string :actor, null: false
      t.string :note
      t.datetime :created_at, null: false
    end
    add_index :api_key_events, %i[api_key_id created_at]
    add_index :api_key_events, %i[customer_id created_at]
  end
end

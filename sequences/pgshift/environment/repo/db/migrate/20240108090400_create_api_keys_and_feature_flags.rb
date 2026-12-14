class CreateApiKeysAndFeatureFlags < ActiveRecord::Migration[7.1]
  def change
    create_table :api_keys do |t|
      t.string :token_digest, null: false
      t.references :customer, foreign_key: true
      t.string :kind, null: false
      t.string :label, null: false
      t.timestamps
    end
    add_index :api_keys, :token_digest, unique: true
    add_index :api_keys, :label, unique: true

    create_table :feature_flags do |t|
      t.string :name, null: false
      t.references :customer, null: false, foreign_key: true, index: false
      t.boolean :enabled, null: false, default: false
      t.timestamps
    end
    add_index :feature_flags, %i[name customer_id], unique: true
  end
end

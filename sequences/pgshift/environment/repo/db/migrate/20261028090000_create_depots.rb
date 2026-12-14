# Depots (shift 0042-depots): the sites vans leave from. Until now the warehouse was one site and a region
# was a van run; the second depot (opened for the east and south runs) makes the region-to-site mapping
# data. A region is served by exactly one depot at a time; depot_regions keeps the history (`until_on`).
class CreateDepots < Shift::SafeMigration
  shift "0042-depots"
  phase :expand

  def change
    create_table :depots do |t|
      t.string :code, null: false
      t.string :name, null: false
      t.string :address, null: false
      t.string :postcode, null: false
      t.string :phone
      t.boolean :active, null: false, default: true
      t.timestamps
    end
    add_index :depots, :code, unique: true

    create_table :depot_regions do |t|
      t.references :depot, null: false, foreign_key: true
      t.string :region, null: false
      t.date :from_on, null: false
      t.date :until_on
      t.timestamps
    end
    add_index :depot_regions, :region, unique: true, where: "until_on IS NULL", name: "index_depot_regions_current"
  end
end

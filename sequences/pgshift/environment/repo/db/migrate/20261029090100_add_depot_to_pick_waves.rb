# Pick waves by depot (shift 0045-wave-depots, expand): a wave is picked at the depot that serves its region.
# Nullable while the backfill runs; the planner fills it for new waves.
class AddDepotToPickWaves < Shift::SafeMigration
  shift "0045-wave-depots"
  phase :expand

  def change
    add_column :pick_waves, :depot_id, :bigint
  end
end

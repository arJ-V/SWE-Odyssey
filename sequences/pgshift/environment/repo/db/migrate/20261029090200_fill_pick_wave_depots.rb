# Backfill of 0045-wave-depots: every wave so far was picked at the main depot, whatever its region (the
# second depot took its first waves after this shift shipped).
class FillPickWaveDepots < Shift::SafeMigration
  shift "0045-wave-depots"
  phase :backfill
  disable_ddl_transaction!

  def up
    backfill_in_batches :pick_waves,
                        set: "depot_id = (SELECT id FROM depots WHERE code = 'MAIN')",
                        where: "depot_id IS NULL AND EXISTS (SELECT 1 FROM depots WHERE code = 'MAIN')"
  end

  def down; end
end

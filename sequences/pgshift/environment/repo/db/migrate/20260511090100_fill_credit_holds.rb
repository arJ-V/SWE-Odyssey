# Backfill of 0029-credit-holds: every customer on hold before holds were recorded gets an open hold, so
# the staff console can list and lift it like any other. Its reason is `legacy`; the time is the
# customer's last change, the best we know.
class FillCreditHolds < Shift::SafeMigration
  shift "0029-credit-holds"
  phase :backfill

  def up
    execute <<~SQL
      INSERT INTO credit_holds (customer_id, reason, note, placed_at, placed_by, created_at, updated_at)
      SELECT c.id, 'legacy', 'on hold before holds were recorded', c.updated_at, 'shift:0029-credit-holds', now(), now()
        FROM customers c
       WHERE c.status = 'on_hold'
         AND NOT EXISTS (SELECT 1 FROM credit_holds h WHERE h.customer_id = c.id AND h.released_at IS NULL)
    SQL
  end

  def down; end
end

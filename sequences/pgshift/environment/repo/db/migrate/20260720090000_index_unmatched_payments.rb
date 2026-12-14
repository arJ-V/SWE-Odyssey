# Credit control's worklist of payments the bank file could not match to an invoice
# (GET /staff/payments?unmatched=true), newest first.
class IndexUnmatchedPayments < Shift::SafeMigration
  shift "0032-unmatched-payments"
  phase :expand
  disable_ddl_transaction!

  def up
    add_index_concurrently :payments, :received_on, name: "index_payments_unmatched", where: "invoice_id IS NULL"
  end
end

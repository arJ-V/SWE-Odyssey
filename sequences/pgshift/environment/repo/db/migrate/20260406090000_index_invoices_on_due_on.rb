# GET /invoices?overdue=true.
class IndexInvoicesOnDueOn < Shift::SafeMigration
  shift "0020-overdue-invoices"
  phase :expand
  disable_ddl_transaction!

  def up
    add_index_concurrently :invoices, :due_on, name: "index_invoices_on_due_on", where: "status = 'issued'"
  end
end

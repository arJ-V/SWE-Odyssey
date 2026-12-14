# Invoice numbers are unique (ADR 0007).
class IndexInvoicesOnNumber < Shift::SafeMigration
  shift "0017-invoice-numbering"
  phase :expand
  disable_ddl_transaction!

  def up
    add_index_concurrently :invoices, :number, name: "index_invoices_on_number", unique: true
  end
end

# Finance tracks which invoices customers have fetched (GET /invoices/:id/pdf).
class AddDownloadedAtToInvoices < Shift::SafeMigration
  shift "0019-invoice-downloads"
  phase :expand

  def change
    add_column :invoices, :downloaded_at, :datetime
  end
end

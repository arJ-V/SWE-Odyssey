class IssueInvoiceJob < ApplicationJob
  def perform(order_id:)
    Invoices::Issue.call(Order.find(order_id))
  end
end

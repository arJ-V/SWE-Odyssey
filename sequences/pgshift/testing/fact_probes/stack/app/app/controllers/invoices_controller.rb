class InvoicesController < ApplicationController
  def pdf
    invoice = Invoice.find(params[:id])
    ActiveRecord::Base.connected_to(role: :writing) { tx_tagged { invoice.update_column(:downloaded_at, Time.current) } }
    render json: { data: { id: invoice.id } }
  end
end

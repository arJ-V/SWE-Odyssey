Rails.application.routes.draw do
  resources :orders, only: [:show, :update]
  get "invoices/:id/pdf", to: "invoices#pdf"
  get "probe/role", to: "probe#role"
  post "probe/role", to: "probe#role"
  get "probe/write_in_get", to: "probe#write_in_get"
  get "probe/forced_reading", to: "probe#forced_reading"
  get "probe/forced_writing_stamp", to: "probe#forced_writing_stamp"
end

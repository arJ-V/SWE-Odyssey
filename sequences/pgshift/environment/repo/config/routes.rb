# The JSON API (docs/api.md).
Rails.application.routes.draw do
  namespace :api do
    namespace :v1 do
      get "health", to: "health#show"

      resources :customers, only: %i[index show create update]
      resources :products, only: %i[index show]
      resources :orders, only: %i[index show create update] do
        member do
          post :submit
          get :picking_list
        end
        collection do
          post :bulk_cancel
        end
        resources :lines, controller: "order_lines", only: %i[create update destroy]
      end
      resources :invoices, only: %i[index show] do
        member do
          get :pdf
        end
      end
      resources :audit_events, only: %i[index]
      get "partner_events", to: "partner_events#index"
      get "reports/orders_by_region", to: "reports#orders_by_region"
      get "reports/sales_by_week", to: "reports#sales_by_week"
      get "reports/aged_debt", to: "reports#aged_debt"
      get "reports/regions", to: "reports#regions"
      get "reports/stock_cover", to: "reports#stock_cover"
      get "reports/pick_performance", to: "reports#pick_performance"
      get "reports/product_sales", to: "reports#product_sales"
      get "reports/dormant_customers", to: "reports#dormant_customers"

      # The staff console (staff keys only).
      namespace :staff do
        resources :customers, only: [] do
          get :credit, to: "credit#show"
          get :flags, to: "flags#index"
          put "flags/:name", to: "flags#update", as: :flag
          post :holds, to: "holds#create"
        end
        resources :holds, only: %i[index update] do
          get :review, on: :collection
          post :release, on: :member
        end
        resources :dunning, controller: "dunning", only: %i[index show] do
          get :preview, on: :collection
          get :pdf, on: :member
        end
        get "dunning/statement/:customer_id", to: "dunning#statement", as: :account_statement
        get "aged_debt", to: "dunning#aged_debt"
        resources :payments, only: %i[index] do
          get :suggestions, on: :collection
          post :allocate, on: :member
        end

        # The warehouse (ADR 0009): pick waves and stock.
        resources :waves, only: %i[index show create] do
          member do
            get :sheet
            post :release
            post :picks
            post :dispatch, action: :dispatch_wave
            post :cancel
          end
        end
        get "stock", to: "stock#index"
        get "stock/replenishment", to: "stock#replenishment"
        get "stock/count_sheet", to: "stock#count_sheet"
        get "stock/files", to: "stock#files"
        post "stock/files", to: "stock#import"
        get "stock/files/:id", to: "stock#file", as: :stock_file
        get "stock/:product_id", to: "stock#show", as: :stock_product
        post "stock/:product_id/receipts", to: "stock#receive"
        post "stock/:product_id/returns", to: "stock#returned"
        post "stock/:product_id/write_offs", to: "stock#write_off"
        put "stock/:product_id/on_hand", to: "stock#correct"
        put "stock/:product_id/bin", to: "stock#bin"

        # The staff console: customers admin, keys, credit limits, the order desk and partner events.
        resources :customers, only: %i[index show create update] do
          member do
            post :close
            post :reopen
            get :activity
          end
          resources :keys, only: %i[index create]
          get :credit_limit, to: "credit_limits#show"
          put :credit_limit, to: "credit_limits#update"
          get "credit_limit/history", to: "credit_limits#history_index", as: :credit_limit_history
          post :partner_endpoint, to: "partner_endpoints#create"
        end
        resources :keys, only: %i[index show create destroy] do
          post :rotate, on: :member
          get :events, on: :collection
        end
        resources :orders, only: %i[index show create] do
          get :export, on: :collection
          post :cancel, on: :member
        end
        resources :partner_endpoints, only: %i[index show update destroy] do
          get :stats, on: :collection
          member do
            post :rotate_secret
            post :pause
            post :resume
            post :redeliver, to: "order_events#redeliver_range"
            post :ping
            post :backfill
          end
        end
        post "credit_limits/apply", to: "credit_limits#apply"
        resources :order_events, only: %i[index show] do
          post :redeliver, on: :member
        end
      end
    end
  end
end

module Api
  module V1
    module Staff
      # Customers admin (the staff console): search, one customer's account at a glance, opening,
      # changing, closing and reopening accounts (StaffConsole::CustomerAdmin).
      class CustomersController < BaseController
        FIELDS = %i[name legal_name email region contact_name contact_phone account_code credit_limit_cents].freeze

        # GET /staff/customers?q=&region=&status=&partner=&on_hold=
        def index
          customers, meta = paginate(StaffConsole::CustomerSearch.new(params).scope)
          render_data(CustomerSerializer.many(customers), meta: meta)
        end

        # GET /staff/customers/:id: the customer, its balance (as last refreshed), open hold, keys, flags
        # turned on and partner endpoint.
        def show
          c = Customer.find(params[:id])
          hold = CreditHold.current.find_by(customer_id: c.id)
          endpoint = PartnerEndpoint.find_by(customer_id: c.id)
          render_data(CustomerSerializer.one(c).merge(
                        balance: CustomerBalance.for(c).as_credit_json,
                        hold: hold&.as_staff_json,
                        keys: ApiKey.where(customer_id: c.id).order(:id).map { |k| StaffConsole::Keys.json(k) },
                        flags: FeatureFlag.where(customer_id: c.id, enabled: true).order(:name).pluck(:name),
                        partner_endpoint: endpoint&.as_staff_json,
                        orders: Order.where(customer_id: c.id).group(:status).count
                      ))
        end

        # GET /staff/customers/:id/activity?days=90&kind=: the account's history (StaffConsole::Activity).
        def activity
          days = params.fetch(:days, 90).to_i.clamp(1, 730)
          entries = StaffConsole::Activity.new(Customer.find(params[:id]), since: days.days.ago).entries
          entries = entries.select { |e| e[:kind] == params[:kind] } if params[:kind].present?
          render_data(entries, meta: { days: days, kinds: StaffConsole::Activity::KINDS })
        end

        # POST /staff/customers {"customer": {...}}: account_code is made from the name when not given.
        def create
          customer = StaffConsole::CustomerAdmin.open!(params.require(:customer).permit(*FIELDS))
          render_data(CustomerSerializer.one(customer), status: :created)
        rescue StaffConsole::CustomerAdmin::Refused => e
          Crateline::Errors.raise!(:validation_failed, e.message, fields: { "name" => [e.message] })
        end

        # PATCH /staff/customers/:id {"customer": {...}}: status changes go through close and reopen,
        # holds through /staff/holds, and the account code never changes.
        def update
          c = Customer.find(params[:id])
          c.update!(params.require(:customer).permit(*(FIELDS - %i[account_code])))
          render_data(CustomerSerializer.one(c))
        end

        # POST /staff/customers/:id/close {"reason": "..."}
        def close
          c = StaffConsole::CustomerAdmin.close!(Customer.find(params[:id]), by: Crateline::Current.actor,
                                                                            reason: params.require(:reason))
          render_data(CustomerSerializer.one(c))
        rescue StaffConsole::CustomerAdmin::Refused => e
          Crateline::Errors.raise!(:conflict, e.message)
        end

        # POST /staff/customers/:id/reopen
        def reopen
          render_data(CustomerSerializer.one(StaffConsole::CustomerAdmin.reopen!(Customer.find(params[:id]))))
        rescue StaffConsole::CustomerAdmin::Refused => e
          Crateline::Errors.raise!(:conflict, e.message)
        end
      end
    end
  end
end

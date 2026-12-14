module StaffConsole
  # The console's customer search: `q` matches an account code exactly or the start of the trading name
  # (case-insensitive), with filters for region, status, a partner endpoint and an open credit hold.
  # Ordered by account code. Runs on whatever role the request reads with.
  class CustomerSearch
    FILTERS = %i[q region status partner on_hold].freeze

    def initialize(params)
      @q = params[:q].to_s.strip
      @region = params[:region].presence
      @status = params[:status].presence
      @partner = boolean(params[:partner])
      @on_hold = boolean(params[:on_hold])
    end

    def scope
      scope = Customer.order(:account_code)
      scope = scope.where("customers.account_code = :code OR customers.name ILIKE :start", code: @q.upcase, start: "#{like(@q)}%") if @q.present?
      scope = scope.where(region: @region) if @region
      scope = scope.where(status: @status) if @status
      scope = partner_filter(scope) unless @partner.nil?
      scope = scope.where(id: CreditHold.current.select(:customer_id)) if @on_hold
      scope
    end

    private

    def partner_filter(scope)
      endpoints = PartnerEndpoint.active.select(:customer_id)
      @partner ? scope.where(id: endpoints) : scope.where.not(id: endpoints)
    end

    def like(text) = text.gsub(/[\\%_]/) { |c| "\\#{c}" }

    def boolean(value) = value.nil? || value == "" ? nil : ActiveModel::Type::Boolean.new.cast(value)
  end
end

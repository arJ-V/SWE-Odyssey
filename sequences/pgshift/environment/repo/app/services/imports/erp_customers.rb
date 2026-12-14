module Imports
  # The ERP's weekly customer export (`bin/rails imports:customers[file]`): one row per account, with
  # the name the customer trades under, its registered company, contact and depot. Accounts that are new
  # are created; existing ones take the ERP's values for the fields it owns. Each customer is saved
  # through the model, so its changes are validated and audited like any other (the rake task tags the
  # file as the actor). An account "on stop" in the ERP is put on hold (reason `erp`); one taken off
  # stop has that hold lifted. Holds placed by credit control for other reasons are left alone.
  #
  # Columns: account, trading_name, registered_name, email, depot, contact, phone, credit_limit, on_stop.
  class ErpCustomers
    REQUIRED = %w[account trading_name registered_name email depot].freeze
    OPTIONAL = %w[contact phone credit_limit on_stop].freeze

    # The ERP's depots and the regions they serve.
    DEPOTS = { "LEEDS" => "north", "NEWCASTLE" => "north", "BRISTOL" => "south", "SOUTHAMPTON" => "south",
               "NORWICH" => "east", "IPSWICH" => "east", "CARDIFF" => "west", "EXETER" => "west" }.freeze

    Change = Struct.new(:line, :account_code, :name, :action, :fields, keyword_init: true) do
      def to_s
        detail = fields.empty? ? "" : ": #{fields.join(', ')}"
        "line #{line}: #{action} #{account_code} #{name}#{detail}"
      end
    end

    Result = Struct.new(:file, :changes, :errors, :dry_run, keyword_init: true) do
      def count(action) = changes.count { |c| c.action == action }

      def summary
        "#{file}: #{count('created')} created, #{count('updated')} updated, #{count('unchanged')} unchanged, " \
          "#{count('held')} held, #{count('released')} released, #{errors.size} error(s)#{' (dry run: nothing saved)' if dry_run}"
      end
    end

    def self.call(path, dry_run: false, by: Crateline::Current.actor) = new(path, by: by).call(dry_run: dry_run)

    def initialize(path, by:)
      @file = CsvFile.new(path, required: REQUIRED, optional: OPTIONAL)
      @by = by || "import:#{@file.name}"
    end

    def call(dry_run: false)
      changes = []
      errors = []
      rows = @file.rows
      existing = Customer.where(account_code: rows.map { |r| r[:account].to_s.upcase }).index_by(&:account_code)
      Customer.transaction do
        rows.each do |row|
          change = Customer.transaction(requires_new: true) { apply(row, existing) }
          changes.concat(Array(change))
        rescue ActiveRecord::RecordInvalid, CsvFile::Invalid, Credit::Holds::NotAllowed => e
          errors << "line #{row.line}: #{row[:account]}: #{e.message}"
        end
        raise ActiveRecord::Rollback if dry_run
      end
      Result.new(file: @file.name, changes: changes, errors: errors, dry_run: dry_run)
    end

    private

    def apply(row, existing)
      code = row.fetch(:account).upcase
      customer = existing[code] || Customer.new(account_code: code, status: "active")
      created = customer.new_record?
      customer.assign_attributes(attributes(row))
      fields = created ? [] : customer.changed
      customer.save! if customer.changed?
      changes = [Change.new(line: row.line, account_code: code, name: customer.name,
                            action: created ? "created" : (fields.empty? ? "unchanged" : "updated"), fields: fields)]
      hold = stop(row, customer)
      changes << hold if hold
      changes
    end

    def attributes(row)
      attrs = { name: row.fetch(:trading_name), legal_name: row.fetch(:registered_name), email: row.fetch(:email).downcase,
                region: region(row) }
      attrs[:contact_name] = row[:contact] unless row.blank?(:contact)
      attrs[:contact_phone] = row[:phone] unless row.blank?(:phone)
      attrs[:credit_limit_cents] = CsvFile.pence(row[:credit_limit], line: row.line, column: "credit_limit") unless row.blank?(:credit_limit)
      attrs
    end

    def region(row)
      DEPOTS.fetch(row.fetch(:depot).upcase) { raise CsvFile::Invalid, "line #{row.line}: unknown depot #{row[:depot].inspect}" }
    end

    # The ERP's "on stop" flag, as an `erp` hold.
    def stop(row, customer)
      return if row.blank?(:on_stop)

      on_stop = %w[y yes true 1].include?(row[:on_stop].downcase)
      hold = CreditHold.current.find_by(customer_id: customer.id)
      if on_stop && hold.nil? && customer.status == "active"
        Credit::Holds.place!(customer, reason: "erp", by: @by, note: "on stop in the ERP (#{@file.name})")
        Change.new(line: row.line, account_code: customer.account_code, name: customer.name, action: "held", fields: [])
      elsif !on_stop && hold&.reason == "erp"
        Credit::Holds.release!(hold, by: @by, note: "off stop in the ERP (#{@file.name})")
        Change.new(line: row.line, account_code: customer.account_code, name: customer.name, action: "released", fields: [])
      end
    end
  end
end

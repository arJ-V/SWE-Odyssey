module Imports
  # The other half of the ERP customer sync (`bin/rails imports:erp_holds[path]`, nightly after the hold
  # review): the accounts whose hold state changed since the last export, as the ERP's "on stop" file,
  # so the ERP's sales ledger and our holds agree. Holds that came from the ERP itself (reason `erp`)
  # are left out: the ERP already knows.
  #
  # Columns, as the ERP's import screen expects them: ACCOUNT, ON STOP (Y/N), REASON, SINCE.
  class ErpHoldsExport
    HEADER = ["ACCOUNT", "ON STOP", "REASON", "SINCE"].freeze

    Result = Struct.new(:path, :rows, keyword_init: true)

    def self.call(path, since:) = new(since).call(path)

    def initialize(since)
      @since = since
    end

    def rows
      changed = CreditHold.where.not(reason: "erp").includes(:customer)
                          .where("placed_at >= :t OR released_at >= :t", t: @since).order(:customer_id, :placed_at)
      changed.group_by(&:customer_id).map do |_, holds|
        latest = holds.last
        customer = latest.customer
        on_stop = CreditHold.current.where(customer_id: customer.id).where.not(reason: "erp").exists?
        since = on_stop ? latest.placed_at : (latest.released_at || latest.placed_at)
        [customer.account_code, on_stop ? "Y" : "N", on_stop ? latest.reason.upcase : "", since.to_date.strftime("%d/%m/%Y")]
      end
    end

    def call(path)
      out = rows
      File.open(path, "w") do |f|
        f << Imports::CsvFile.line(HEADER)
        out.each { |row| f << Imports::CsvFile.line(row) }
      end
      Result.new(path: path, rows: out.size)
    end
  end
end

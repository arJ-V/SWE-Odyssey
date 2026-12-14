require "fileutils"
require "json"
require "socket"

module Statements
  # The month-end statement export (bin/exporter, runbook month-end.md): for every customer with
  # invoices issued in the month, one statement listing them (number, issue date, due date, total,
  # the order's reference) under the customer's trading name, with the balance credit control holds for
  # the customer (ADR 0008), as a PDF per customer and one line of statements.jsonl. Every statement of a
  # run is cut at the same moment: the run reads customers, balances, orders and invoices in one
  # REPEATABLE READ transaction and renders each statement inside it. The run is recorded in export_runs.
  class Export
    def self.latest_month
      Invoice.maximum(:issued_at)&.strftime("%Y-%m")
    end

    def self.customers_in(month)
      Invoice.where(issued_at: range(month)).distinct.count(:customer_id)
    end

    def self.range(month)
      start = Time.utc(*month.split("-").map(&:to_i))
      start...(start.next_month)
    end

    def initialize(month:, dir:, pace: Rails.configuration.x.statements.pace)
      @month = month
      @dir = File.join(dir, month)
      @pace = pace
    end

    def call
      run = ExportRun.create!(month: @month, status: "running", started_at: Time.current, output_dir: @dir,
                              runner: "#{Socket.gethostname}:#{Process.pid}", statements: 0)
      FileUtils.mkdir_p(@dir)
      count = 0
      File.open(File.join(@dir, "statements.jsonl"), "w") do |jsonl|
        Invoice.transaction(isolation: :repeatable_read) do
          customers.each do |customer|
            statement = statement_for(customer)
            jsonl.puts(JSON.generate(statement))
            File.binwrite(File.join(@dir, "#{customer.account_code}.pdf"), render(statement))
            count += 1
            sleep(@pace) if @pace.positive?
          end
        end
      end
      run.update!(status: "done", statements: count, finished_at: Time.current)
      run
    rescue StandardError
      run&.update_columns(status: "failed", statements: count, finished_at: Time.current)
      raise
    end

    private

    # The month's customers, each with its balance brought forward (0 without a balance row).
    def customers
      Customer.where(id: Invoice.where(issued_at: self.class.range(@month)).select(:customer_id))
              .joins("LEFT JOIN customer_balances b ON b.customer_id = customers.id")
              .select("customers.*", "coalesce(b.outstanding_cents, 0) AS balance_cents", "b.refreshed_at AS balance_at")
              .order(:account_code).to_a
    end

    def statement_for(customer)
      invoices = Invoice.includes(:order).where(customer_id: customer.id, issued_at: self.class.range(@month)).order(:number)
      { month: @month, account_code: customer.account_code, name: customer.name,
        invoices: invoices.map do |i|
          { number: i.number, issued_on: i.issued_at.to_date.iso8601, due_on: i.due_on.iso8601,
            total_cents: i.total_cents, order_reference: i.order.reference }
        end,
        total_cents: invoices.sum(&:total_cents), balance_cents: customer.balance_cents.to_i }
    end

    def render(statement)
      lines = ["STATEMENT #{statement[:month]}", statement[:name], "Account #{statement[:account_code]}", ""]
      statement[:invoices].each do |i|
        lines << format("%-16s %s  due %s  %10.2f  %s", i[:number], i[:issued_on], i[:due_on], i[:total_cents] / 100.0, i[:order_reference])
      end
      lines << "" << format("Total %.2f", statement[:total_cents] / 100.0)
      lines << format("Balance brought forward %.2f", statement[:balance_cents] / 100.0)
      Crateline::PdfWriter.render(lines)
    end
  end
end

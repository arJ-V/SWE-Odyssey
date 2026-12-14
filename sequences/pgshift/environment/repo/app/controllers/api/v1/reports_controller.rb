module Api
  module V1
    # Staff reports. Each reads in one REPEATABLE READ transaction, so every figure of a report is
    # taken at the same moment.
    class ReportsController < BaseController
      rescue_from "Reports::Report::Invalid" do |e|
        render_error(Crateline::Errors::Error.new(:validation_failed, e.message, fields: { e.field => ["is not allowed"] }))
      end

      # Orders, lines and revenue by region and week, with each region's best-selling products.
      # ?since=<time> (default: 90 days ago).
      def orders_by_region
        require_staff!
        since = time_param(:since) || 90.days.ago
        report = ApplicationRecord.transaction(isolation: :repeatable_read) do
          weeks = Order.joins(:customer).where(placed_at: since..).where.not(status: "cancelled")
                       .group("customers.region", Arel.sql("date_trunc('week', orders.placed_at)"))
                       .order(Arel.sql("1, 2"))
                       .pluck("customers.region", Arel.sql("date_trunc('week', orders.placed_at)"),
                              Arel.sql("count(*)"), Arel.sql("sum(orders.total_cents)"))
          lines = OrderLine.joins(order: :customer).where(orders: { placed_at: since.. }).where.not(orders: { status: "cancelled" })
                           .group("customers.region").pluck("customers.region", Arel.sql("count(*)"), Arel.sql("sum(order_lines.quantity)"))
                           .to_h { |r, n, q| [r, { lines: n, cases: q }] }
          top = OrderLine.joins(:product, order: :customer).where(orders: { placed_at: since.. })
                         .group("customers.region", "products.sku", "products.title")
                         .order(Arel.sql("customers.region, sum(order_lines.quantity) DESC"))
                         .pluck("customers.region", "products.sku", "products.title", Arel.sql("sum(order_lines.quantity)"))
                         .group_by(&:first).transform_values { |rows| rows.first(5).map { |_, sku, title, q| { sku: sku, title: title, cases: q } } }
          Customer::REGIONS.map do |region|
            rows = weeks.select { |r, *| r == region }
            { region: region, orders: rows.sum { _1[2] }, revenue_cents: rows.sum { _1[3].to_i },
              weeks: rows.map { |_, week, n, cents| { week: week.to_date, orders: n, revenue_cents: cents.to_i } },
              **lines.fetch(region, { lines: 0, cases: 0 }), top_products: top.fetch(region, []) }
          end
        end
        render_data({ since: since, regions: report })
      end

      # Sales by ISO week (Reports::SalesByWeek). ?from=&to= (default: the last 12 weeks), ?region=,
      # ?product_id=; ?format=csv for the weeks as CSV.
      def sales_by_week
        require_staff!
        to = date_param(:to) || Date.current
        respond_report(Reports::SalesByWeek.call(from: date_param(:from) || (to - 83), to: to, region: params[:region].presence,
                                                 product_id: params[:product_id].presence))
      end

      # Aged debt from the ledger (Reports::AgedDebt). ?on= (default: today), ?region=, ?min_cents=.
      def aged_debt
        require_staff!
        respond_report(Reports::AgedDebt.call(on: date_param(:on) || Date.current, region: params[:region].presence,
                                              min_cents: params.fetch(:min_cents, 1)))
      end

      # Each region against the period before (Reports::RegionSummary). ?from=&to= (default: the last 28 days).
      def regions
        require_staff!
        to = date_param(:to) || Date.current
        respond_report(Reports::RegionSummary.call(from: date_param(:from) || (to - 27), to: to))
      end

      # The warehouse's stock cover (Reports::StockCover). ?weeks= (default 4), ?on=.
      def stock_cover
        require_staff!
        respond_report(Reports::StockCover.call(weeks: params.fetch(:weeks, 4), on: date_param(:on) || Date.current))
      end

      # The warehouse's picking by day and region (Reports::PickPerformance). ?from=&to= (default: the last
      # 14 days), ?region=.
      def pick_performance
        require_staff!
        to = date_param(:to) || Date.current
        respond_report(Reports::PickPerformance.call(from: date_param(:from) || (to - 13), to: to, region: params[:region].presence))
      end

      # Sales by product and month against a year before (Reports::ProductSales). ?from=&to= (default: the
      # last three months), ?region=, ?min_cases=.
      def product_sales
        require_staff!
        to = date_param(:to) || Date.current
        respond_report(Reports::ProductSales.call(from: date_param(:from) || (to << 2).beginning_of_month, to: to,
                                                  region: params[:region].presence, min_cases: params.fetch(:min_cases, 0)))
      end

      # Customers who have stopped ordering (Reports::DormantCustomers). ?weeks= (default 6), ?on=, ?region=.
      def dormant_customers
        require_staff!
        respond_report(Reports::DormantCustomers.call(weeks: params.fetch(:weeks, 6), on: date_param(:on) || Date.current,
                                                      region: params[:region].presence))
      end

      private

      # A report as {"data": ...}, or as CSV with ?format=csv.
      def respond_report(report)
        return send_data(report.csv, type: "text/csv", filename: report.filename) if params[:format] == "csv"

        render_data(report.to_h)
      end

      def date_param(name)
        Date.iso8601(params[name]) if params[name].present?
      rescue Date::Error
        Crateline::Errors.raise!(:bad_request, "#{name} must be a date (YYYY-MM-DD)", fields: { name.to_s => ["is not a date"] })
      end
    end
  end
end

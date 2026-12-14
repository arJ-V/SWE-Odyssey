class CratelineClient
  module Resources
    # Staff reports. Each is long-running: give it a read timeout to match (CratelineClient.new(...,
    # timeout: 120)).
    class Reports < Base
      # Orders, lines and revenue by region and week since `since` (default: the API's 90 days), with
      # each region's best sellers. Answers [since (Time), [RegionReport, ...]].
      def orders_by_region(since: nil)
        data = connection.get(path("reports", "orders_by_region"), compact(since: since)).data || {}
        [data["since"] && Time.iso8601(data["since"]), RegionReport.many(data["regions"])]
      end
    end
  end
end

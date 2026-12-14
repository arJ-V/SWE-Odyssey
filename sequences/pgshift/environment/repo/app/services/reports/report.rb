module Reports
  # What every staff report shares: its parameters checked once, its figures read in one snapshot
  # (Reports::Snapshot), and the two shapes it is returned in: a JSON document (`to_h`) and a CSV of its
  # main table (`csv`), headers first, money in pounds with two decimals.
  class Report
    class Invalid < StandardError
      attr_reader :field

      def initialize(field, message)
        @field = field
        super(message)
      end
    end

    MAX_DAYS = 731

    def self.call(...) = new(...).call

    def call
      @data, @taken = Snapshot.read { figures }
      self
    end

    def to_h
      { report: name, params: params, as_of: @taken.as_of, seconds: @taken.seconds, **@data }
    end

    def csv
      header, rows = table
      ([header] + rows).map { |values| Imports::CsvFile.line(values) }.join
    end

    def name = self.class.name.demodulize.underscore

    def filename = "#{name}-#{Date.current.iso8601}.csv"

    private

    def params = {}

    # The report's own figures, read inside the snapshot: a Hash.
    def figures = raise(NotImplementedError)

    # [header, rows] of the report's main table, for CSV.
    def table = raise(NotImplementedError)

    def pounds(cents) = format("%.2f", cents.to_i / 100.0)

    def check_range!(from, to)
      raise Invalid.new("from", "from must be on or before to") if from > to
      raise Invalid.new("to", "a report covers at most #{MAX_DAYS} days") if (to - from).to_i > MAX_DAYS
    end

    def check_region!(region)
      return if region.nil? || Customer::REGIONS.include?(region)

      raise Invalid.new("region", "region must be one of #{Customer::REGIONS.join(', ')}")
    end

    def sql_date(date) = ApplicationRecord.connection.quote(date.iso8601)
  end
end

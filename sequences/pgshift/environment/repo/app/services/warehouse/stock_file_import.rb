module Warehouse
  # Imports the warehouse's stock count (a CSV the handheld scanners export after a count): one row per
  # bin counted, `sku`, `counted` (cases), and optionally `bin` when the product was found somewhere
  # else. For each stocked product counted, a difference from stock_levels.on_hand becomes a `count`
  # movement (Warehouse::StockLedger) naming the file; a product found in a new bin moves its StockBin.
  #
  # Refused before anything is written: a file already imported (same digest), a file without the
  # columns. Kept as problems, the rest still applied: a SKU we do not stock, a count that is not a
  # whole number of cases, a stocked product the file does not count (the count was partial: its
  # figure stays as it is). With `check: true` nothing is written: the result (an unsaved StockFile,
  # status `checked`) says what the import would do.
  class StockFileImport
    class Refused < StandardError; end

    Result = Struct.new(:file, :corrections, :problems, keyword_init: true) do
      def summary
        "#{file.source_file}: #{file.rows_count} row(s), #{corrections.size} correction(s) (net #{format('%+d', file.net_cases)} cases), " \
          "#{problems.size} problem(s)#{' (checked only)' if file.status == 'checked'}"
      end
    end

    def self.call(...) = new(...).call

    def initialize(path, counted_on:, by:, check: false)
      @csv = Imports::CsvFile.new(path, required: %w[sku counted], optional: %w[bin])
      @counted_on = counted_on
      @by = by
      @check = check
    end

    def call
      digest = @csv.digest
      if (earlier = StockFile.find_by(source_digest: digest))
        raise Refused, "#{@csv.name} was imported on #{earlier.created_at.to_date.iso8601} as #{earlier.source_file}"
      end

      rows = @csv.rows
      levels = StockLevel.includes(:product).to_a.index_by { |l| l.product.sku }
      problems = []
      counted = {}
      bins = {}
      rows.each do |row|
        sku = row[:sku].to_s.upcase
        level = levels[sku]
        next problems << problem(row, sku, "not a stocked product") unless level
        next problems << problem(row, sku, "counted twice (first on line #{counted[sku][:line]})") if counted[sku]
        next problems << problem(row, sku, "counted is not a whole number of cases") unless row[:counted].to_s.match?(/\A\d+\z/)

        counted[sku] = { line: row.line, cases: row[:counted].to_i, level: level }
        bins[level.product_id] = row[:bin].upcase if row[:bin].present?
      end
      (levels.keys - counted.keys).sort.each { |sku| problems << { "line" => nil, "sku" => sku, "message" => "not counted" } }

      corrections = counted.values.filter_map do |c|
        delta = c[:cases] - c[:level].on_hand
        { product_id: c[:level].product_id, sku: c[:level].product.sku, was: c[:level].on_hand, counted: c[:cases], delta: delta } unless delta.zero?
      end
      file = StockFile.new(source_file: @csv.name, source_digest: digest, counted_on: @counted_on, status: @check ? "checked" : "applied",
                           rows_count: rows.size, corrections_count: corrections.size, net_cases: corrections.sum { |c| c[:delta] },
                           problems: problems, imported_by: @by)
      return Result.new(file: file, corrections: corrections, problems: problems) if @check

      ApplicationRecord.transaction do
        file.save!
        corrections.each { |c| StockLedger.counted!(c[:product_id], delta: c[:delta], file: file, by: @by) }
        file.update!(problems: problems) if move_bins(bins, problems)
      end
      Result.new(file: file, corrections: corrections, problems: problems)
    end

    private

    def problem(row, sku, message) = { "line" => row.line, "sku" => sku, "message" => message }

    # Moves products found in another bin; true when a bin could not be used (a new problem).
    def move_bins(bins, problems)
      before = problems.size
      bins.each do |product_id, bin|
        record = StockBin.find_or_initialize_by(product_id: product_id)
        next if record.bin == bin

        record.pick_sequence ||= (StockBin.maximum(:pick_sequence) || 0) + 10
        record.bin = bin
        problems << { "line" => nil, "sku" => record.product.sku, "message" => "bin #{bin} is not a bin" } unless record.save
      end
      problems.size > before
    end
  end
end

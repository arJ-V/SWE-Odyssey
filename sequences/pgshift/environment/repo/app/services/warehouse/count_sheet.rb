module Warehouse
  # The stock count sheet: every stocked product in the pickers' walking order (bins first, then the
  # products without a bin by SKU), as the CSV the handheld scanners load. Counters fill `counted`, and
  # change `bin` where they found a product elsewhere; the file comes back through
  # Warehouse::StockFileImport. The sheet is blind (it does not print what the system expects), so a
  # count is a count; `?aisle=` prints one aisle for a rolling count.
  class CountSheet
    HEADER = %w[bin sku title unit counted].freeze

    def self.call(...) = new(...).call

    def initialize(aisle: nil)
      @aisle = aisle&.upcase
    end

    def rows
      bins = StockBin.all.index_by(&:product_id)
      levels = StockLevel.includes(:product).to_a
      levels.select! { |l| bins[l.product_id]&.aisle == @aisle } if @aisle
      levels.sort_by { |l| (b = bins[l.product_id]) ? [0, b.pick_sequence, l.product.sku] : [1, 0, l.product.sku] }.map do |l|
        [bins[l.product_id]&.bin, l.product.sku, l.product.title, l.product.unit, nil]
      end
    end

    def call
      ([HEADER] + rows).map { |values| Imports::CsvFile.line(values) }.join
    end

    def filename = "stock-count-#{Date.current.strftime('%Y%m%d')}#{"-#{@aisle}" if @aisle}.csv"
  end
end

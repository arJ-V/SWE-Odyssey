module Imports
  # The buying team's price file (`bin/rails imports:price_list[file,effective_on]`), imported as a draft
  # PriceList: one item per SKU with its new price, and the products the list adds (an unknown SKU with
  # a title and a unit). Nothing changes for customers until the list is applied on its effective date
  # (PriceListApply). A file is imported once; a list for the same month gets a suffix (PL-2026-10-B).
  #
  # Columns: sku, price (pounds), and for a new product title and unit.
  class PriceList
    REQUIRED = %w[sku price].freeze
    OPTIONAL = %w[title unit].freeze
    # A change larger than this, either way, is listed for the buying team to confirm before applying.
    LARGE_CHANGE_PERCENT = 25

    class Refused < StandardError; end

    Result = Struct.new(:list, :warnings, keyword_init: true) do
      def summary
        "#{list.reference} (effective #{list.effective_on.iso8601}): #{list.items_count} item(s), " \
          "#{list.new_products_count} new product(s), #{warnings.size} warning(s)"
      end
    end

    def self.call(path, effective_on:, by: Crateline::Current.actor) = new(path, effective_on: effective_on, by: by).call

    def initialize(path, effective_on:, by:)
      @file = CsvFile.new(path, required: REQUIRED, optional: OPTIONAL)
      @effective_on = effective_on
      @by = by || "import:#{@file.name}"
    end

    def call
      digest = @file.digest
      if (earlier = ::PriceList.find_by(source_digest: digest))
        raise Refused, "#{@file.name} was imported already as #{earlier.reference}"
      end
      raise Refused, "the effective date #{@effective_on.iso8601} has passed" if @effective_on < Date.current

      items, warnings = read_items
      list = ::PriceList.new(reference: reference, effective_on: @effective_on, status: "draft", source_file: @file.name,
                             source_digest: digest, uploaded_by: @by, items_count: items.size,
                             new_products_count: items.count(&:new_product?))
      list.items = items
      list.save!
      Result.new(list: list, warnings: warnings)
    end

    private

    def read_items
      rows = @file.rows
      skus = rows.map { |r| r[:sku].to_s.upcase }
      dupes = skus.tally.select { |_, n| n > 1 }.keys
      raise CsvFile::Invalid, "#{@file.name}: #{dupes.join(', ')} listed more than once" if dupes.any?

      products = Product.where(sku: skus).index_by(&:sku)
      warnings = []
      items = rows.map do |row|
        sku = row.fetch(:sku).upcase
        price = CsvFile.pence(row.fetch(:price), line: row.line, column: "price")
        product = products[sku]
        item = PriceListItem.new(sku: sku, price_cents: price, product_id: product&.id, previous_cents: product&.price_cents,
                                 title: row[:title].presence || product&.title, unit: row[:unit].presence || product&.unit)
        raise CsvFile::Invalid, "line #{row.line}: #{sku} is a new product and needs a title and a unit" if product.nil? && (item.title.blank? || item.unit.blank?)

        change = item.change_percent
        warnings << "line #{row.line}: #{sku} #{product.title} changes by #{change}%" if change && change.abs > LARGE_CHANGE_PERCENT
        warnings << "line #{row.line}: #{sku} is retired; the list makes it sellable again" if product && !product.active
        item
      end
      [items, warnings]
    end

    def reference
      base = ::PriceList.reference_for(@effective_on)
      taken = ::PriceList.where("reference = ? OR reference LIKE ?", base, "#{base}-%").pluck(:reference)
      return base if taken.empty?

      suffix = ("B".."Z").find { |s| !taken.include?("#{base}-#{s}") } or raise Refused, "too many lists for #{base}"
      "#{base}-#{suffix}"
    end
  end
end

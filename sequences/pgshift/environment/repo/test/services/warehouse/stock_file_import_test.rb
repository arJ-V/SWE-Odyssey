require "test_helper"
require "support/warehouse_helpers"

class StockFileImportTest < ActiveSupport::TestCase
  include WarehouseHelpers

  setup do
    StockLevel.delete_all
    @a = stock!(product(0), on_hand: 40, bin: "B02-1-C", sequence: 20)
    @b = stock!(product(1), on_hand: 12)
    @c = stock!(product(2), on_hand: 7)
  end

  def import(path, **opts) = Warehouse::StockFileImport.call(path, counted_on: Date.new(2026, 11, 22), by: "import:count.csv", **opts)

  test "differences become count movements naming the file; the same file is applied once" do
    path = count_file("#{product(0).sku},38,", "#{product(1).sku},12,", "#{product(2).sku.downcase},9,")
    result = import(path)

    assert_equal "applied", result.file.status
    assert_equal [[product(0).sku, -2], [product(2).sku, 2]], result.corrections.map { |c| [c[:sku], c[:delta]] }
    assert_equal 0, result.file.net_cases
    assert_equal [38, 12, 9], [@a, @b, @c].map { |l| StockLevel.find(l.product_id).on_hand }
    assert_equal [result.file.id], StockMovement.where(kind: "count").distinct.pluck(:stock_file_id)
    assert_match(/2 correction\(s\)/, result.summary)

    error = assert_raises(Warehouse::StockFileImport::Refused) { import(path) }
    assert_match(/was imported on/, error.message)
  end

  test "rows it cannot use are problems, and the rest still applies" do
    path = count_file("#{product(0).sku},41,", "SKU-99999,3,", "#{product(1).sku},ten,", "#{product(0).sku},40,")
    result = import(path)
    messages = result.problems.map { |p| [p["sku"], p["message"]] }
    assert_includes messages, ["SKU-99999", "not a stocked product"]
    assert_includes messages, [product(1).sku, "counted is not a whole number of cases"]
    assert_includes messages, [product(2).sku, "not counted"]
    assert(messages.any? { |_, m| m.start_with?("counted twice") })
    assert_equal 41, StockLevel.find(@a.product_id).on_hand
    assert_equal 12, StockLevel.find(@b.product_id).on_hand
    assert_equal result.problems, result.file.reload.problems
  end

  test "a product found in another bin moves there" do
    import(count_file("#{product(0).sku},40,d07-4-a", "#{product(1).sku},12,", "#{product(2).sku},7,"))
    assert_equal "D07-4-A", StockBin.find_by(product_id: @a.product_id).bin
  end

  test "a check writes nothing" do
    result = import(count_file("#{product(0).sku},30,"), check: true)
    assert_equal "checked", result.file.status
    refute result.file.persisted?
    assert_equal 40, StockLevel.find(@a.product_id).on_hand
    assert_equal 0, StockFile.count
  end

  test "a file without the columns is refused" do
    file = Tempfile.new(["count", ".csv"])
    file.write("sku,qty\nSKU-00001,1\n")
    file.close
    assert_raises(Imports::CsvFile::Invalid) { import(file.path) }
  end
end

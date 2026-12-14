require "test_helper"
require "support/warehouse_helpers"

class WarehouseAndSalesReportsTest < ActiveSupport::TestCase
  include WarehouseHelpers

  test "pick performance times each wave from release to picked and counts short lines by reason" do
    stock!(product(0), on_hand: 100)
    submitted_order(account_code: "BRA-0002", lines: 2)
    wave = plan_wave(region: "south")
    released = Time.current - 3.hours
    Warehouse::Waves.release!(wave, by: "key:1", at: released)
    short = wave.wave_lines.reload.find { |l| l.product_id == product(0).id }
    picks = wave.wave_lines.to_h { |l| [l.id, l == short ? [l.quantity - 1, "damaged"] : [l.quantity, nil]] }
    Warehouse::Waves.record_picks!(wave, picks, by: "key:1", at: released + 95.minutes)

    report = Reports::PickPerformance.call(from: Date.current, to: Date.current, region: "south").to_h
    day = report[:days].sole
    assert_equal [1, 95, 95], [day[:waves], day[:pick_minutes][:median], day[:pick_minutes][:max]]
    assert_equal [1, 1, { "damaged" => 1 }], [day[:short_lines], day[:short_cases], day[:short_reasons]]
    assert_nil day[:dispatch_minutes][:median]
    assert_equal day[:lines], report[:totals][:lines]
    assert_operator report[:totals][:short_rate_pct], :>, 0
  end

  test "a cancelled wave is counted apart" do
    submitted_order(account_code: "COR-0003")
    Warehouse::Waves.cancel!(plan_wave(region: "east"), by: "key:1")
    report = Reports::PickPerformance.call(from: Date.current, to: Date.current, region: "east").to_h
    assert_equal 1, report[:totals][:cancelled]
    assert_equal 0, report[:totals][:waves]
  end

  test "product sales by month, with the share of revenue and the year before" do
    p = product(0)
    make_order(status: "shipped", lines: 1, issued_at: Time.utc(2026, 10, 5, 9))
    make_order(status: "shipped", lines: 1, issued_at: Time.utc(2026, 11, 5, 9))
    make_order(status: "shipped", lines: 1, issued_at: Time.utc(2025, 10, 5, 9))
    report = Reports::ProductSales.call(from: Date.new(2026, 10, 1), to: Date.new(2026, 11, 30), region: "north").to_h
    row = report[:products].find { |r| r[:sku] == p.sku }
    assert row
    assert_operator row[:cases], :>=, 4
    assert_equal %w[2026-10 2026-11], row[:months].map { |m| m[:month] }.first(2)
    assert_operator row[:cases_year_before], :>=, 2
    assert_equal report[:products].sum { |r| r[:revenue_cents] }, report[:totals][:revenue_cents]
    assert_in_delta 100.0, report[:products].sum { |r| r[:share_pct] }, 0.5
    assert_equal "2026-10-01", report[:params][:from]
  end

  test "dormant customers: active customers quiet for the weeks asked, never-orderers included" do
    on = Date.new(2026, 11, 30)
    make_order(account_code: "ALD-0001", status: "shipped", lines: 1, issued_at: Time.utc(2026, 11, 25, 9))
    make_order(account_code: "BRA-0002", status: "shipped", lines: 2, issued_at: Time.utc(2026, 8, 3, 9))
    rows = Reports::DormantCustomers.call(weeks: 6, on: on).to_h[:customers].index_by { |r| r[:account_code] }
    refute rows.key?("ALD-0001"), "ordered five days ago"
    bra = rows.fetch("BRA-0002")
    assert_equal [16, 1], [bra[:weeks_quiet], bra[:orders_in_12_weeks_before]]
    assert_operator bra[:spend_in_12_weeks_before_cents], :>, 0
    assert_nil rows.fetch("COR-0003")[:last_order_at], "never ordered"
    assert_equal "BRA-0002", rows.values.first[:account_code], "the biggest spenders first"
  end

  test "a closed customer is not dormant" do
    Customer.find_by!(account_code: "DUN-0004").update!(status: "closed")
    rows = Reports::DormantCustomers.call(weeks: 6, region: "west").to_h[:customers]
    refute_includes rows.map { |r| r[:account_code] }, "DUN-0004"
  end

  test "the count sheet lists stocked products in walking order, blind" do
    StockLevel.delete_all
    stock!(product(0), on_hand: 9, bin: "B02-1-A", sequence: 20)
    stock!(product(1), on_hand: 4, bin: "A01-1-A", sequence: 10)
    stock!(product(2), on_hand: 7)
    lines = Warehouse::CountSheet.call.lines
    assert_equal "bin,sku,title,unit,counted\n", lines.first
    assert_equal ["A01-1-A", "B02-1-A", ""], lines.drop(1).map { |l| l.split(",").first }
    refute(lines.any? { |l| l.include?(",9,") || l.include?(",4,") })
    assert_equal [product(1).sku], Warehouse::CountSheet.new(aisle: "a01").rows.map(&:second)
  end

  test "a filled count sheet imports back" do
    StockLevel.delete_all
    stock!(product(0), on_hand: 9, bin: "B02-1-A")
    filled = Warehouse::CountSheet.call.sub(/,\n\z/, ",11\n")
    path = count_file(name: "rolling")
    File.write(path, filled)
    result = Warehouse::StockFileImport.call(path, counted_on: Date.current, by: "import:rolling.csv")
    assert_equal [2], result.corrections.map { |c| c[:delta] }
    assert_empty result.problems
  end
end

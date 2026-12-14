require "test_helper"
require "support/warehouse_helpers"

class ReportsTest < ActiveSupport::TestCase
  include WarehouseHelpers

  def week_of(rows, date) = rows.find { |w| w[:week] == date.beginning_of_week.iso8601 }

  test "sales by week counts sold orders by week of placing, with zero weeks and best sellers" do
    monday = Date.new(2026, 11, 2)
    sold = make_order(status: "shipped", lines: 2, issued_at: Time.utc(2026, 11, 3, 10))
    make_order(status: "cancelled", lines: 2, issued_at: Time.utc(2026, 11, 3, 11))
    make_order(status: "draft", lines: 2, issued_at: Time.utc(2026, 11, 4, 11))
    report = Reports::SalesByWeek.call(from: monday, to: Date.new(2026, 11, 22), region: "north").to_h

    assert_equal %w[2026-11-02 2026-11-09 2026-11-16], report[:weeks].map { |w| w[:week] }
    week = week_of(report[:weeks], monday)
    assert_operator week[:orders], :>=, 1
    assert_operator week[:revenue_cents], :>=, sold.total_cents
    assert week_of(report[:weeks], Date.new(2026, 11, 16)), "a week without orders is still a row"
    assert_includes report[:top_products].map { |p| p[:sku] }, sold.order_lines.first.product.sku
    assert_equal report[:weeks].sum { |w| w[:cases] }, report[:totals][:cases]
    assert_equal "sales_by_week", report[:report]
  end

  test "sales by week for one region leaves other regions' orders out" do
    args = { from: Date.new(2026, 11, 2), to: Date.new(2026, 11, 8) }
    north = Reports::SalesByWeek.call(**args, region: "north").to_h[:totals][:orders]
    south = Reports::SalesByWeek.call(**args, region: "south").to_h[:totals][:orders]
    make_order(status: "shipped", lines: 2, issued_at: Time.utc(2026, 11, 3, 10))
    assert_equal north + 1, Reports::SalesByWeek.call(**args, region: "north").to_h[:totals][:orders]
    assert_equal south, Reports::SalesByWeek.call(**args, region: "south").to_h[:totals][:orders]
  end

  test "the sales CSV has a header and a row per week, money in pounds" do
    make_order(status: "shipped", lines: 1, issued_at: Time.utc(2026, 11, 3, 10))
    csv = Reports::SalesByWeek.call(from: Date.new(2026, 11, 2), to: Date.new(2026, 11, 15)).csv.lines
    assert_equal "week,orders,lines,cases,revenue\n", csv.first
    assert_equal 3, csv.size
    assert_match(/\A2026-11-02,\d+,\d+,\d+,\d+\.\d{2}\n\z/, csv[1])
  end

  test "aged debt ages each unpaid invoice less what was paid against it" do
    on = Date.new(2026, 11, 30)
    old = make_order(account_code: "BRA-0002", status: "shipped", invoiced: true, issued_at: Time.utc(2026, 7, 1, 9)).invoice
    recent = make_order(account_code: "BRA-0002", status: "shipped", invoiced: true, issued_at: Time.utc(2026, 11, 20, 9)).invoice
    Payment.create!(customer: old.customer, invoice: old, amount_cents: 100, received_on: Date.new(2026, 8, 1), bank_reference: "BK-T-1")
    Payment.create!(customer: old.customer, amount_cents: 250, received_on: Date.new(2026, 11, 1), bank_reference: "BK-T-2")

    report = Reports::AgedDebt.call(on: on, region: "south").to_h
    row = report[:customers].find { |r| r[:account_code] == "BRA-0002" }
    assert row
    assert_equal old.total_cents - 100, row[:over_90]
    assert_equal recent.total_cents, row[:not_due]
    assert_equal old.total_cents - 100 + recent.total_cents, row[:owed_cents]
    assert_equal 250, row[:unallocated_cents]
    assert_equal row[:owed_cents] - 250, row[:net_cents]
    assert_equal ["south"], report[:regions].map { |r| r[:region] }
  end

  test "a paid invoice is no longer debt" do
    owed = -> { Reports::AgedDebt.call(on: Date.new(2026, 11, 30), region: "west").to_h[:customers].find { |r| r[:account_code] == "DUN-0004" }&.dig(:owed_cents).to_i }
    order = make_order(account_code: "DUN-0004", status: "shipped", invoiced: true, issued_at: Time.utc(2026, 6, 1, 9))
    before = owed.call
    order.invoice.update!(status: "paid")
    assert_equal before - order.total_cents, owed.call
  end

  test "the region summary compares each region with the period before" do
    make_order(account_code: "COR-0003", status: "shipped", lines: 2, issued_at: Time.utc(2026, 11, 10, 9))
    make_order(account_code: "COR-0003", status: "cancelled", lines: 1, issued_at: Time.utc(2026, 11, 11, 9))
    report = Reports::RegionSummary.call(from: Date.new(2026, 11, 1), to: Date.new(2026, 11, 30)).to_h
    east = report[:regions].find { |r| r[:region] == "east" }
    assert_operator east[:orders], :>=, 1
    assert_operator east[:cancelled], :>=, 1
    assert_equal Customer::REGIONS, report[:regions].map { |r| r[:region] }
    assert_equal "2026-10-02", report[:params][:previous_from]
    assert east[:customers_by_status].key?("on_hold")
  end

  test "stock cover puts the products with the least cover first" do
    StockLevel.delete_all
    slow = stock!(product(0), on_hand: 100, bin: "A01-1-A")
    quick = stock!(product(1), on_hand: 20, reserved: 4)
    StockMovement.create!(product_id: quick.product_id, kind: "pick", quantity: -32, recorded_by: "key:1", occurred_at: 3.days.ago)
    StockMovement.create!(product_id: slow.product_id, kind: "receipt", quantity: 50, recorded_by: "key:1", occurred_at: 2.days.ago)
    report = Reports::StockCover.call(weeks: 4).to_h
    first, second = report[:products]
    assert_equal [product(1).sku, 8.0, 2.0], [first[:sku], first[:weekly_picked], first[:weeks_cover]]
    assert_equal [product(0).sku, nil, 50, "A01-1-A"], [second[:sku], second[:weeks_cover], second[:received], second[:bin]]
  end

  test "reports refuse a range backwards or too long, and an unknown region" do
    assert_raises(Reports::Report::Invalid) { Reports::SalesByWeek.new(from: Date.new(2026, 2, 1), to: Date.new(2026, 1, 1)) }
    assert_raises(Reports::Report::Invalid) { Reports::SalesByWeek.new(from: Date.new(2020, 1, 1), to: Date.new(2026, 1, 1)) }
    assert_raises(Reports::Report::Invalid) { Reports::AgedDebt.new(region: "middle") }
    assert_raises(Reports::Report::Invalid) { Reports::StockCover.new(weeks: 0) }
  end

  test "a report reads in one snapshot and says when it was taken" do
    report = Reports::StockCover.call.to_h
    assert report[:as_of]
    assert_kind_of Float, report[:seconds]
  end
end

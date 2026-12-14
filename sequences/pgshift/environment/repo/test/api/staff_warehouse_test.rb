require "test_helper"
require "support/warehouse_helpers"

class StaffWarehouseApiTest < ActionDispatch::IntegrationTest
  include WarehouseHelpers

  def auth(token = staff_token) = { "Authorization" => "Bearer #{token}" }

  def data = response.parsed_body["data"]

  test "a wave is planned, printed, released, picked and dispatched over the API" do
    stock!(product(0), on_hand: 60, reserved: 4, bin: "A03-1-A")
    order = submitted_order(account_code: "DUN-0004", lines: 2)

    post "/api/v1/staff/waves", params: { wave: { region: "west" } }, headers: auth, as: :json
    assert_response :created
    wave = data["waves"].find { |w| w["orders"].positive? }
    id = wave["id"]

    get "/api/v1/staff/waves/#{id}/sheet", headers: auth
    assert_response :ok
    assert_includes data["orders"].map { |o| o["reference"] }, order.reference
    get "/api/v1/staff/waves/#{id}/sheet?format=text", headers: auth
    assert_match(/\AWAVE SHEET W-\d{8}-W\d/, response.body)

    post "/api/v1/staff/waves/#{id}/release", headers: auth, as: :json
    assert_response :ok
    assert_equal "picking", order.reload.status
    post "/api/v1/staff/waves/#{id}/release", headers: auth, as: :json
    assert_response :conflict

    get "/api/v1/staff/waves/#{id}", headers: auth
    picks = data["lines"].map { |l| { line_id: l["id"], picked: l["quantity"] } }
    post "/api/v1/staff/waves/#{id}/picks", params: { picks: picks }, headers: auth, as: :json
    assert_response :ok
    assert_equal ["picked", 0], [data["status"], data["unpicked_lines"]]

    post "/api/v1/staff/waves/#{id}/dispatch", headers: auth, as: :json
    assert_response :ok
    assert_equal "dispatched", data["status"]
    assert_equal "shipped", order.reload.status

    get "/api/v1/staff/waves?status=dispatched&region=west", headers: auth
    assert_includes data.map { |w| w["id"] }, id
  end

  test "picks must be whole numbers" do
    submitted_order
    wave = plan_wave
    Warehouse::Waves.release!(wave, by: "key:1")
    post "/api/v1/staff/waves/#{wave.id}/picks", params: { picks: [{ line_id: wave.wave_lines.first.id, picked: "two" }] }, headers: auth, as: :json
    assert_response :unprocessable_entity
  end

  test "planning needs a known region" do
    post "/api/v1/staff/waves", params: { wave: { region: "middle" } }, headers: auth, as: :json
    assert_response :unprocessable_entity
    assert response.parsed_body.dig("error", "fields").key?("region")
  end

  test "stock: the list, a product's movements, a delivery, a write-off and a correction" do
    level = stock!(product(1), on_hand: 10, reserved: 2, bin: "B01-1-A", reorder_level: 9, reorder_cases: 40)
    get "/api/v1/staff/stock?below_reorder=true", headers: auth
    assert_response :ok
    assert_includes data.map { |l| l["product_id"] }, level.product_id

    post "/api/v1/staff/stock/#{level.product_id}/receipts", params: { cases: 24, delivery_note: "DN-500001" }, headers: auth, as: :json
    assert_response :created
    post "/api/v1/staff/stock/#{level.product_id}/write_offs", params: { cases: 3, reason: "crushed" }, headers: auth, as: :json
    assert_response :created
    put "/api/v1/staff/stock/#{level.product_id}/on_hand", params: { on_hand: 30, reason: "recount" }, headers: auth, as: :json
    assert_response :ok
    post "/api/v1/staff/stock/#{level.product_id}/write_offs", params: { cases: 99, reason: "crushed" }, headers: auth, as: :json
    assert_response :unprocessable_entity

    get "/api/v1/staff/stock/#{level.product_id}", headers: auth
    assert_equal 30, data["on_hand"]
    assert_equal %w[adjust write_off receipt], data["movements"].map { |m| m["kind"] }
    assert_equal "B01-1-A", data["bin"]

    get "/api/v1/staff/stock/#{product(5).id}", headers: auth
    assert_response :not_found
  end

  test "a stock count is imported once and listed with its corrections" do
    StockLevel.delete_all
    level = stock!(product(0), on_hand: 15)
    body = { stock_file: { name: "stock-count-20261122.csv", counted_on: "2026-11-22", content: "sku,counted\n#{product(0).sku},13\n" } }
    post "/api/v1/staff/stock/files", params: body.deep_merge(stock_file: { check: true }), headers: auth, as: :json
    assert_response :ok
    assert_equal "checked", data["status"]
    assert_equal 15, StockLevel.find(level.product_id).on_hand

    post "/api/v1/staff/stock/files", params: body, headers: auth, as: :json
    assert_response :created
    file_id = data["id"]
    assert_equal 13, StockLevel.find(level.product_id).on_hand
    post "/api/v1/staff/stock/files", params: body, headers: auth, as: :json
    assert_response :conflict

    get "/api/v1/staff/stock/files/#{file_id}", headers: auth
    assert_equal [-2], data["corrections"].map { |c| c["quantity"] }
    get "/api/v1/staff/stock/files", headers: auth
    assert_includes data.map { |f| f["id"] }, file_id
  end

  test "the count sheet comes as CSV, one aisle or all" do
    StockLevel.delete_all
    stock!(product(0), on_hand: 5, bin: "C03-1-A")
    stock!(product(1), on_hand: 5, bin: "D01-1-A", sequence: 20)
    get "/api/v1/staff/stock/count_sheet", headers: auth
    assert_response :ok
    assert_equal "text/csv", response.media_type
    assert_equal 3, response.body.lines.size
    get "/api/v1/staff/stock/count_sheet?aisle=C03", headers: auth
    assert_equal 2, response.body.lines.size
    assert_match(/stock-count-\d{8}-C03\.csv/, response.headers["Content-Disposition"])
  end

  test "the replenishment list" do
    StockLevel.delete_all
    level = stock!(product(0), on_hand: 3, bin: "A01-1-A", reorder_level: 5, reorder_cases: 50)
    get "/api/v1/staff/stock/replenishment", headers: auth
    assert_response :ok
    assert_equal [[level.product_id, 50]], data.map { |l| [l["product_id"], l["order_cases"]] }
  end

  test "customer keys cannot reach the warehouse" do
    get "/api/v1/staff/waves", headers: auth(customer_token)
    assert_response :forbidden
    get "/api/v1/staff/stock", headers: auth(customer_token)
    assert_response :forbidden
  end
end

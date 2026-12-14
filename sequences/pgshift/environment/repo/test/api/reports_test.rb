require "test_helper"

class ReportsApiTest < ActionDispatch::IntegrationTest
  def auth(token = staff_token) = { "Authorization" => "Bearer #{token}" }

  def data = response.parsed_body["data"]

  test "each report answers as JSON with its parameters and when it was taken" do
    make_order(status: "shipped", lines: 2, issued_at: 3.days.ago)
    reports = { "sales_by_week" => "weeks", "aged_debt" => "customers", "regions" => "regions", "stock_cover" => "products",
                "pick_performance" => "days", "product_sales" => "products", "dormant_customers" => "customers" }
    reports.each do |name, key|
      get "/api/v1/reports/#{name}", headers: auth
      assert_response :ok, name
      assert_equal name == "regions" ? "region_summary" : name, data["report"]
      assert data.key?(key), "#{name} has #{key}"
      assert data["as_of"], name
    end
  end

  test "a report comes as CSV with ?format=csv" do
    get "/api/v1/reports/sales_by_week?format=csv&from=2026-11-02&to=2026-11-15", headers: auth
    assert_response :ok
    assert_equal "text/csv", response.media_type
    assert_equal "week,orders,lines,cases,revenue", response.body.lines.first.chomp
    assert_equal 3, response.body.lines.size
    get "/api/v1/reports/aged_debt.csv", headers: auth
    assert_response :ok
    assert response.body.start_with?("account_code,name,region,status,invoices,oldest_due_on,not_due,")
  end

  test "bad parameters are refused" do
    get "/api/v1/reports/sales_by_week?from=2026-12-01&to=2026-11-01", headers: auth
    assert_response :unprocessable_entity
    assert response.parsed_body.dig("error", "fields").key?("from")
    get "/api/v1/reports/sales_by_week?from=yesterday", headers: auth
    assert_response :bad_request
    get "/api/v1/reports/aged_debt?region=middle", headers: auth
    assert_response :unprocessable_entity
  end

  test "the newer reports take their own parameters" do
    get "/api/v1/reports/dormant_customers?weeks=1", headers: auth
    assert_response :unprocessable_entity
    get "/api/v1/reports/product_sales?from=2026-10-14&to=2026-11-02&min_cases=5", headers: auth
    assert_response :ok
    assert_equal %w[2026-10-01 2026-11-30], [data["params"]["from"], data["params"]["to"]]
    get "/api/v1/reports/pick_performance.csv?region=north", headers: auth
    assert_response :ok
    assert response.body.start_with?("pick_on,region,waves,cancelled,")
  end

  test "reports are for staff keys" do
    get "/api/v1/reports/sales_by_week", headers: auth(customer_token)
    assert_response :forbidden
  end
end

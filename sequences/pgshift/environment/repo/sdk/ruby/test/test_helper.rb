require "json"
require "tmpdir"
require "minitest/autorun"
require "crateline_client"

# A transport that answers from a script of responses and records every request. A scripted answer is
# a RawResponse, an exception class or instance (raised), or a Hash (answered as 200 JSON).
class FakeTransport
  Request = Struct.new(:method, :path, :headers, :body) do
    def json = body && JSON.parse(body)
  end

  attr_reader :requests, :resets

  def initialize(*answers)
    @answers = answers
    @requests = []
    @resets = 0
  end

  def <<(answer)
    @answers << answer
    self
  end

  def call(method, path, headers, body)
    @requests << Request.new(method, path, headers, body)
    answer = @answers.shift
    raise "FakeTransport: no answer left for #{method.upcase} #{path}" if answer.nil?
    raise answer if answer.is_a?(Exception) || (answer.is_a?(Class) && answer <= Exception)

    answer.is_a?(Hash) ? FakeTransport.json(200, answer) : answer
  end

  def reset = @resets += 1

  def self.json(status, body, headers = {})
    all = { "content-type" => ["application/json; charset=utf-8"] }
    headers.each { |k, v| all[k.downcase] = Array(v) }
    CratelineClient::RawResponse.new(status, all, JSON.generate(body))
  end

  def self.error(status, code, message, fields: nil)
    error = { "code" => code, "message" => message }
    error["fields"] = fields if fields
    json(status, { "error" => error })
  end
end

module ClientHelpers
  def client_with(*answers, **options)
    @transport = FakeTransport.new(*answers)
    @slept = []
    client = CratelineClient.new("https://api.crateline.example", token: "ck_test", transport: @transport, **options)
    client.connection.instance_variable_set(:@sleeper, ->(s) { @slept << s })
    client
  end

  def requests = @transport.requests
  def last_request = @transport.requests.last

  def order_json(id: 41, status: "draft", lines: nil, **extra)
    json = { "id" => id, "reference" => "PO-#{id}", "status" => status, "placed_at" => "2026-10-05T09:12:00Z",
             "submitted_at" => nil, "total_cents" => 4_520,
             "customer" => { "id" => 3, "account_code" => "COR-0003", "name" => "Corvid Grocers" },
             "updated_at" => "2026-10-05T09:12:00Z" }
    json["lines"] = lines if lines
    json.merge(extra.transform_keys(&:to_s))
  end

  def line_json(id: 7, quantity: 4)
    { "id" => id, "product_id" => 12, "sku" => "SKU-10012", "title" => "Rolled oats 1 kg", "quantity" => quantity,
      "unit_price_cents" => 1_130, "line_total_cents" => 1_130 * quantity }
  end
end

Minitest::Test.include(ClientHelpers)

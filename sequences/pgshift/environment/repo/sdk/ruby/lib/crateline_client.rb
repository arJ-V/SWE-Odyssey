require "json"
require "net/http"
require "uri"

require_relative "crateline_client/version"
require_relative "crateline_client/errors"
require_relative "crateline_client/cookie_jar"
require_relative "crateline_client/transport"
require_relative "crateline_client/connection"
require_relative "crateline_client/model"
require_relative "crateline_client/models"
require_relative "crateline_client/page"
require_relative "crateline_client/resources/base"
require_relative "crateline_client/resources/customers"
require_relative "crateline_client/resources/products"
require_relative "crateline_client/resources/orders"
require_relative "crateline_client/resources/invoices"
require_relative "crateline_client/resources/audit_events"
require_relative "crateline_client/resources/reports"
require_relative "crateline_client/resources/staff"

# The Crateline API from Ruby (docs/partner-api.md in this gem; docs/api.md in the main repository).
#
#   client = CratelineClient.new("https://api.crateline.example", token: ENV["CRATELINE_TOKEN"])
#   order = client.orders.create(reference: "PO-1001")
#   client.orders.add_line(order.id, product_id: 12, quantity: 4)
#   client.orders.submit(order.id)
#   client.invoices.each(status: "issued") { |invoice| puts invoice.number }
#
# Resources answer models (CratelineClient::Order, ::Invoice, ...); every field the API sends is
# readable with [] even when this version of the gem has no method for it. The 1.x calls
# (`get`, `post`, `patch`, `delete` with a path, answering the envelope's data as a Hash) still work.
#
# One client keeps one connection open, keeps the cookies the API sets (as a browser would, for any
# load balancer stickiness), and retries a request that failed to connect or answered 502, 503 or 504,
# up to three times. A client is not shared between threads: make one per thread.
class CratelineClient
  attr_reader :connection

  def initialize(base_url, token:, retries: 3, timeout: 15, transport: nil, logger: nil, user_agent: nil)
    @connection = Connection.new(base_url, token: token, retries: retries, timeout: timeout,
                                           transport: transport, logger: logger, user_agent: user_agent)
  end

  def customers = @customers ||= Resources::Customers.new(connection)
  def products = @products ||= Resources::Products.new(connection)
  def orders = @orders ||= Resources::Orders.new(connection)
  def invoices = @invoices ||= Resources::Invoices.new(connection)
  def audit_events = @audit_events ||= Resources::AuditEvents.new(connection)
  def reports = @reports ||= Resources::Reports.new(connection)
  def staff = @staff ||= Resources::Staff.new(connection)

  # GET /health: {"status" => "ok", "schema_version" => ...}; needs no key.
  def health = connection.get("/api/v1/health").data

  # The 1.x interface: a path under the host and a JSON body; the answer's "data".
  def get(path) = connection.get(path).data
  def post(path, body = {}) = connection.post(path, body).data
  def patch(path, body = {}) = connection.patch(path, body).data
  def delete(path) = connection.delete(path).data

  # Ends the kept-open connection (a later request opens a new one).
  def close = connection.close
end

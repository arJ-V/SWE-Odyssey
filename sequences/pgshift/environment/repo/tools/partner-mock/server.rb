#!/usr/bin/env ruby
# A partner's point-of-sale endpoint, for the local stack: takes the partner feed's signed order events
# the way a partner must (README.md), keeps what it accepted, and can be told to fail. Plain Ruby, no
# gems, so it runs outside the app's bundle:
#
#   ruby tools/partner-mock/server.rb --port 4100 --secret whsec_... [--fail-every 3] [--status 503] [--gone]
#
# POST /<any path>  an order event: 204 once accepted (again 204 for an event already accepted),
#                   401 for a missing, stale or wrong signature, 400 for a body that is not an event
# GET  /events      what was accepted, in order, as JSON
# GET  /health      200
require "json"
require "openssl"
require "socket"
require "optparse"

module PartnerMock
  TOLERANCE = 300

  class Server
    attr_reader :port, :accepted, :refused

    def initialize(port:, secret:, fail_every: nil, fail_status: 503, gone: false, log: nil, bind: "127.0.0.1")
      @server = TCPServer.new(bind, port)
      @port = @server.addr[1]
      @secret = secret
      @fail_every = fail_every
      @fail_status = fail_status
      @gone = gone
      @log = log
      @accepted = []
      @refused = []
      @seen = {}
      @posts = 0
      @lock = Mutex.new
    end

    def run
      loop do
        client = @server.accept
        Thread.new(client) { |c| serve(c) }
      end
    rescue IOError, Errno::EBADF
      nil # closed
    end

    def start
      @thread = Thread.new { run }
      self
    end

    def stop
      @server.close
      @thread&.join(1)
    end

    def serve(client)
      method, path, headers, body = read_request(client)
      status, reply = route(method, path, headers, body)
      write_response(client, status, reply)
    rescue StandardError => e
      write_response(client, 500, { error: e.message }) rescue nil
    ensure
      client.close
    end

    def route(method, path, headers, body)
      return [200, { ok: true }] if method == "GET" && path == "/health"
      return [200, @lock.synchronize { @accepted.dup }] if method == "GET" && path == "/events"
      return [405, { error: "POST an event" }] unless method == "POST"

      @lock.synchronize { receive(headers, body) }
    end

    private

    def receive(headers, body)
      @posts += 1
      return [410, { error: "gone" }] if @gone
      return [@fail_status, { error: "told to fail" }] if @fail_every && (@posts % @fail_every).zero?

      problem = signature_problem(headers["x-crateline-signature"], body)
      if problem
        @refused << { delivery: headers["x-crateline-delivery"], reason: problem }
        return [401, { error: problem }]
      end
      event = JSON.parse(body)
      return [400, { error: "not an event" }] unless event.is_a?(Hash) && event["id"] && event["type"] && event["data"]
      return [204, nil] if @seen[event["id"]] # a redelivery: already have it

      @seen[event["id"]] = true
      entry = { id: event["id"], type: event["type"], delivery: headers["x-crateline-delivery"], event: event }
      @accepted << entry
      File.open(@log, "a") { |f| f.puts(JSON.generate(entry)) } if @log
      [204, nil]
    rescue JSON::ParserError
      [400, { error: "body is not JSON" }]
    end

    def signature_problem(header, body)
      return "no signature" if header.to_s.empty?

      parts = header.split(",").to_h { |kv| kv.split("=", 2) }
      t = Integer(parts["t"], exception: false)
      return "no timestamp" unless t
      return "stale timestamp" if (Time.now.to_i - t).abs > TOLERANCE

      expected = OpenSSL::HMAC.hexdigest("SHA256", @secret, "#{t}.#{body}")
      given = parts["v1"].to_s
      return "signature does not match" unless given.bytesize == expected.bytesize && OpenSSL.fixed_length_secure_compare(given, expected)

      nil
    end

    def read_request(client)
      line = client.gets("\r\n").to_s
      method, path, = line.split(" ", 3)
      headers = {}
      while (h = client.gets("\r\n")) && h != "\r\n"
        name, value = h.split(":", 2)
        headers[name.strip.downcase] = value.to_s.strip
      end
      length = headers["content-length"].to_i
      body = length.positive? ? client.read(length) : ""
      [method, path, headers, body]
    end

    def write_response(client, status, reply)
      body = reply.nil? ? "" : JSON.generate(reply)
      client.write("HTTP/1.1 #{status} #{reason(status)}\r\nContent-Type: application/json\r\n" \
                   "Content-Length: #{body.bytesize}\r\nConnection: close\r\n\r\n#{body}")
    end

    def reason(status)
      { 200 => "OK", 204 => "No Content", 400 => "Bad Request", 401 => "Unauthorized", 405 => "Method Not Allowed",
        410 => "Gone", 500 => "Internal Server Error", 502 => "Bad Gateway", 503 => "Service Unavailable" }.fetch(status, "Status")
    end
  end
end

if $PROGRAM_NAME == __FILE__
  options = { port: 4100, secret: ENV["PARTNER_MOCK_SECRET"], fail_every: nil, fail_status: 503, gone: false, log: nil }
  OptionParser.new do |o|
    o.banner = "usage: ruby tools/partner-mock/server.rb --secret SECRET [options]"
    o.on("--port N", Integer) { |v| options[:port] = v }
    o.on("--secret S", "the endpoint's secret (or PARTNER_MOCK_SECRET)") { |v| options[:secret] = v }
    o.on("--fail-every N", Integer, "answer every Nth POST with --status") { |v| options[:fail_every] = v }
    o.on("--status N", Integer) { |v| options[:fail_status] = v }
    o.on("--gone", "answer every POST with 410 Gone") { options[:gone] = true }
    o.on("--log FILE", "append accepted events as JSON lines") { |v| options[:log] = v }
  end.parse!
  abort "partner-mock: --secret is required" if options[:secret].to_s.empty?
  server = PartnerMock::Server.new(**options)
  warn "partner-mock: listening on 127.0.0.1:#{server.port}"
  trap("INT") { exit }
  trap("TERM") { exit }
  server.run
end

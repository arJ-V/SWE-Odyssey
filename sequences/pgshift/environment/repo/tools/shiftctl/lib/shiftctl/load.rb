require "json"
require "net/http"
require "yaml"

module Shiftctl
  # HTTP load against the app with the development keys (db/seeds/dev_keys.yml):
  #
  #   shiftctl load [--clients 20] [--seconds 30] [--mix read=60,write=30,pdf=10] [--url URL ...]
  #
  # read: list a customer's orders, then show one; write: create an order and add and change a line;
  # pdf: download an invoice. Each client keeps its connection open and uses one customer key. Prints
  # requests, failures (5xx and errors) and latencies per kind. Default URLs: the web processes of
  # config/processes.yml.
  class Load
    Sample = Struct.new(:kind, :status, :seconds)

    def self.run(ctx, args)
      clients = Integer(Args.take(args, "--clients", "20"))
      seconds = Float(Args.take(args, "--seconds", "30"))
      mix = parse_mix(Args.take(args, "--mix", "read=60,write=30,pdf=10"))
      urls = []
      while (u = Args.take(args, "--url"))
        urls << u
      end
      urls = Up.web_urls(ctx) if urls.empty?
      load = new(urls: urls, keys: customer_keys(ctx), clients: clients, mix: mix)
      puts "load: #{clients} client(s) for #{seconds}s against #{urls.join(', ')} (#{mix.map { |k, v| "#{k}=#{v}" }.join(',')})"
      load.start
      sleep seconds
      load.stop
      load.report
      load.failures.zero? ? 0 : 1
    end

    def self.parse_mix(text)
      text.split(",").to_h do |part|
        kind, weight = part.split("=")
        raise Error, "load: unknown kind #{kind} (read, write, pdf)" unless %w[read write pdf].include?(kind)

        [kind, Integer(weight)]
      end
    end

    def self.customer_keys(ctx)
      YAML.safe_load(File.read(ctx.path("db/seeds/dev_keys.yml"))).fetch("keys").select { |k| k["kind"] == "customer" }.map { |k| k["token"] }
    end

    attr_reader :samples

    def initialize(urls:, keys:, clients:, mix:, timeout: 30)
      @urls = urls
      @keys = keys
      @clients = clients
      @mix = mix.flat_map { |kind, weight| [kind] * weight }
      @timeout = timeout
      @samples = Queue.new
      @stop = false
      @threads = []
    end

    def start
      @products = get_json(@urls.first, @keys.first, "/api/v1/products?per=200").fetch("data").map { |p| p["id"] }
      @threads = Array.new(@clients) { |i| Thread.new { client(i) } }
    end

    def stop
      @stop = true
      @threads.each(&:join)
    end

    def all_samples
      list = []
      list << @samples.pop until @samples.empty?
      @all = (@all || []) + list
    end

    def failures = all_samples.count { |s| s.status.nil? || s.status >= 500 }

    def report(out: $stdout)
      list = all_samples
      list.group_by(&:kind).sort.each do |kind, rows|
        times = rows.map(&:seconds).sort
        failed = rows.count { |s| s.status.nil? || s.status >= 500 }
        out.puts format("  %-6s %6d requests  %4d failed  p50 %.3fs  p95 %.3fs  max %.3fs", kind, rows.size, failed,
                        times[times.size / 2], times[(times.size * 0.95).floor.clamp(0, times.size - 1)], times.last)
      end
      out.puts "load: #{list.size} request(s), #{failures} failed"
    end

    private

    def client(i)
      key = @keys[i % @keys.size]
      uri = URI(@urls[i % @urls.size])
      rnd = Random.new(i)
      Net::HTTP.start(uri.host, uri.port, open_timeout: @timeout, read_timeout: @timeout) do |http|
        until @stop
          kind = @mix[rnd.rand(@mix.size)]
          send(kind, http, key, rnd)
        end
      end
    rescue StandardError => e
      @samples << Sample.new("connect", nil, 0.0)
      warn "load: client #{i}: #{e.class}: #{e.message}" unless @stop
    end

    def timed(kind, http, request)
      started = Process.clock_gettime(Process::CLOCK_MONOTONIC)
      response = http.request(request)
      @samples << Sample.new(kind, response.code.to_i, Process.clock_gettime(Process::CLOCK_MONOTONIC) - started)
      response
    rescue StandardError
      @samples << Sample.new(kind, nil, Process.clock_gettime(Process::CLOCK_MONOTONIC) - started)
      nil
    end

    def req(klass, path, key, body = nil)
      r = klass.new(path, "Authorization" => "Bearer #{key}", "Content-Type" => "application/json")
      r.body = JSON.generate(body) if body
      r
    end

    def data(response) = response && response.code.to_i < 300 && response.body.to_s != "" ? JSON.parse(response.body)["data"] : nil

    def read(http, key, rnd)
      list = data(timed("read", http, req(Net::HTTP::Get, "/api/v1/orders?per=20&page=#{1 + rnd.rand(3)}", key)))
      return unless list && !list.empty?

      timed("read", http, req(Net::HTTP::Get, "/api/v1/orders/#{list[rnd.rand(list.size)]['id']}", key))
    end

    def write(http, key, rnd)
      order = data(timed("write", http, req(Net::HTTP::Post, "/api/v1/orders", key, { order: { reference: "LOAD-#{rnd.rand(1 << 40)}" } })))
      return unless order

      line = data(timed("write", http, req(Net::HTTP::Post, "/api/v1/orders/#{order['id']}/lines", key,
                                           { line: { product_id: @products[rnd.rand(@products.size)], quantity: 1 + rnd.rand(9) } })))
      return unless line

      timed("write", http, req(Net::HTTP::Patch, "/api/v1/orders/#{order['id']}/lines/#{line['id']}", key, { line: { quantity: 2 + rnd.rand(9) } }))
    end

    def pdf(http, key, rnd)
      list = data(timed("pdf", http, req(Net::HTTP::Get, "/api/v1/invoices?per=10", key)))
      return unless list && !list.empty?

      timed("pdf", http, req(Net::HTTP::Get, "/api/v1/invoices/#{list[rnd.rand(list.size)]['id']}/pdf", key))
    end

    def get_json(url, key, path)
      uri = URI("#{url}#{path}")
      JSON.parse(Net::HTTP.get_response(uri, { "Authorization" => "Bearer #{key}" }).body)
    end
  end
end

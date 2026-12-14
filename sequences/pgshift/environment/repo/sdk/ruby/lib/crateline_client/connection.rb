class CratelineClient
  # One answer of the API: the envelope's "data" and "meta", and the HTTP status and headers.
  Result = Struct.new(:status, :data, :meta, :headers, :body) do
    def request_id = Array(headers && headers["x-request-id"]).first
  end

  # Requests to the API: the key, JSON in and out, the envelope, the cookie jar and the retries.
  #
  # Retries: a request that could not connect (refused, reset, timed out opening) or that answered 502,
  # 503 or 504 is sent again, up to `retries` more times, after 0.2 s, 0.4 s, 0.6 s ... (the same
  # request, whatever its method, as in 1.x). Any other error answer raises at once.
  class Connection
    RETRY_STATUSES = [502, 503, 504].freeze
    RETRY_ERRORS = [Errno::ECONNREFUSED, Errno::ECONNRESET, Errno::EPIPE, Net::OpenTimeout, EOFError].freeze
    BACKOFF = 0.2

    attr_reader :base_uri, :cookies, :retries

    def initialize(base_url, token:, retries: 3, timeout: 15, transport: nil, logger: nil, user_agent: nil,
                   sleeper: ->(seconds) { sleep(seconds) })
      @base_uri = URI(base_url)
      @token = token
      @retries = retries
      @transport = transport || NetHttpTransport.new(@base_uri, timeout: timeout)
      @logger = logger
      @user_agent = user_agent || "crateline_client-ruby/#{VERSION}"
      @sleeper = sleeper
      @cookies = CookieJar.new
    end

    def get(path, params = nil) = request(:get, with_query(path, params))
    def post(path, body = {}) = request(:post, path, body)
    def patch(path, body = {}) = request(:patch, path, body)
    def put(path, body = {}) = request(:put, path, body)
    def delete(path) = request(:delete, path)

    # The raw answer of a GET (a PDF, say): a RawResponse, after the same retries and error handling.
    def get_raw(path, accept:)
      send_with_retries(:get, path, nil, accept: accept)
    end

    def close = @transport.reset

    def request(method, path, body = nil)
      raw = send_with_retries(method, path, body)
      parsed = parse(raw)
      envelope = parsed.is_a?(Hash) ? parsed : {}
      Result.new(raw.status, envelope["data"], envelope["meta"], raw.headers, parsed)
    end

    # `path` with `params` as its query string (nil values left out; arrays as name[]=).
    def with_query(path, params)
      pairs = (params || {}).each_with_object([]) do |(name, value), out|
        next if value.nil?

        if value.is_a?(Array)
          value.each { |v| out << ["#{name}[]", v.to_s] }
        else
          out << [name.to_s, value.respond_to?(:iso8601) ? value.iso8601 : value.to_s]
        end
      end
      return path if pairs.empty?

      "#{path}#{path.include?('?') ? '&' : '?'}#{URI.encode_www_form(pairs)}"
    end

    private

    def send_with_retries(method, path, body, accept: "application/json")
      attempts = 0
      begin
        attempts += 1
        raw = @transport.call(method, path, headers(path, body, accept), body && JSON.generate(body))
        @cookies.store(raw.all("set-cookie"))
        log(method, path, raw.status, attempts)
        if RETRY_STATUSES.include?(raw.status) && attempts <= @retries
          pause(attempts)
          raise RetryAnswer
        end
        raise Error.for(raw.status, parse(raw), request_id: raw.header("x-request-id")) unless (200..299).cover?(raw.status)

        raw
      rescue RetryAnswer
        retry
      rescue *RETRY_ERRORS => e
        @transport.reset
        log(method, path, e.class.name, attempts)
        raise ConnectionFailed.new("#{method.upcase} #{path}: #{e.class}: #{e.message}", attempts: attempts) if attempts > @retries

        pause(attempts)
        retry
      end
    end

    # A 502, 503 or 504 that will be sent again.
    class RetryAnswer < StandardError; end

    def pause(attempts) = @sleeper.call(BACKOFF * attempts)

    def headers(path, body, accept)
      out = { "Authorization" => "Bearer #{@token}", "Accept" => accept, "User-Agent" => @user_agent }
      out["Content-Type"] = "application/json" if body
      cookie = @cookies.header_for(path, secure: @base_uri.scheme == "https")
      out["Cookie"] = cookie if cookie
      out
    end

    def parse(raw)
      return nil if raw.body.to_s.empty?
      return { "raw" => raw.body } unless raw.header("content-type").to_s.include?("json") || raw.body.start_with?("{", "[")

      JSON.parse(raw.body)
    rescue JSON::ParserError
      { "raw" => raw.body }
    end

    def log(method, path, outcome, attempt)
      @logger&.info("crateline_client #{method.upcase} #{path} -> #{outcome}#{" (attempt #{attempt})" if attempt > 1}")
    end
  end
end

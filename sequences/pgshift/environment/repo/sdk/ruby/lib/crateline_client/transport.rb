class CratelineClient
  # What a transport answers: the status, the headers (lower-case names, each an array of values, as
  # Set-Cookie can repeat) and the body.
  RawResponse = Struct.new(:status, :headers, :body) do
    def header(name) = Array(headers[name.downcase]).first
    def all(name) = Array(headers[name.downcase])
  end

  # The HTTP under a Connection: one Net::HTTP session to the API's host, opened on first use and kept
  # open. Anything with `call(method, path, headers, body)` answering a RawResponse, and `reset`, can
  # stand in for it (the gem's tests use one).
  class NetHttpTransport
    METHODS = { get: Net::HTTP::Get, post: Net::HTTP::Post, patch: Net::HTTP::Patch, put: Net::HTTP::Put,
                delete: Net::HTTP::Delete }.freeze

    def initialize(uri, timeout:)
      @uri = uri
      @timeout = timeout
    end

    def call(method, path, headers, body)
      request = METHODS.fetch(method).new(path)
      headers.each { |name, value| request[name] = value }
      request.body = body if body
      response = session.request(request)
      RawResponse.new(response.code.to_i, response.to_hash, response.body.to_s)
    end

    def secure? = @uri.scheme == "https"

    # Drops the session: the next call connects again.
    def reset
      @session&.finish if @session&.started?
    rescue IOError
      nil
    ensure
      @session = nil
    end

    private

    def session
      @session ||= Net::HTTP.start(@uri.host, @uri.port, use_ssl: secure?, open_timeout: @timeout,
                                                        read_timeout: @timeout, write_timeout: @timeout)
    end
  end
end

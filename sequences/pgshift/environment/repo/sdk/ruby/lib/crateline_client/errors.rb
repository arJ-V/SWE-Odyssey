class CratelineClient
  # An answer that is not a success, with its status and body. The API's error body is
  # {"error": {"code", "message", "fields"}}; `code`, `message` and `fields` read it (fields only on
  # 422 validation_failed). Rescue CratelineClient::Error for every API error, or a subclass for one:
  #
  #   rescue CratelineClient::ValidationFailed => e
  #     e.fields   # => {"quantity" => ["must be greater than 0"]}
  class Error < StandardError
    attr_reader :status, :body, :request_id

    def initialize(status, body, request_id: nil)
      @status = status
      @body = body
      @request_id = request_id
      super("HTTP #{status}: #{code || summary}#{" (#{error_message})" if error_message}")
    end

    def code = error_hash["code"]
    def error_message = error_hash["message"]
    def fields = error_hash["fields"] || {}

    # The error class for a status and code: a subclass where one fits, Error otherwise.
    def self.for(status, body, request_id: nil)
      code = body.is_a?(Hash) && body["error"].is_a?(Hash) ? body["error"]["code"] : nil
      klass = CODES[code] || STATUSES[status] || (status >= 500 ? ServerError : Error)
      klass.new(status, body, request_id: request_id)
    end

    private

    def error_hash = body.is_a?(Hash) && body["error"].is_a?(Hash) ? body["error"] : {}

    def summary
      text = body.is_a?(Hash) ? body["raw"] || body.to_s : body.to_s
      text.to_s[0, 80]
    end
  end

  class BadRequest < Error; end
  class Unauthorized < Error; end
  class Forbidden < Error; end
  class NotFound < Error; end
  class Conflict < Error; end
  class ValidationFailed < Error; end
  # 422 feature_disabled: the request uses a feature the customer does not have.
  class FeatureDisabled < Error; end
  class ServerError < Error; end

  # The request never got an answer: the connection was refused, reset or timed out, after the retries.
  class ConnectionFailed < StandardError
    attr_reader :attempts

    def initialize(cause_message, attempts:)
      @attempts = attempts
      super("#{cause_message} (after #{attempts} attempt#{'s' unless attempts == 1})")
    end
  end

  class Error
    CODES = {
      "bad_request" => BadRequest, "unauthorized" => Unauthorized, "forbidden" => Forbidden,
      "not_found" => NotFound, "conflict" => Conflict, "validation_failed" => ValidationFailed,
      "feature_disabled" => FeatureDisabled
    }.freeze
    STATUSES = { 400 => BadRequest, 401 => Unauthorized, 403 => Forbidden, 404 => NotFound, 409 => Conflict,
                 422 => ValidationFailed }.freeze
  end
end

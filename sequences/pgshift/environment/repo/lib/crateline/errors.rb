module Crateline
  # API errors (docs/api.md, "Errors"): {"error": {"code", "message", "fields"}} with the code's status.
  module Errors
    CODES = {
      bad_request: 400,
      unauthorized: 401,
      forbidden: 403,
      not_found: 404,
      conflict: 409,
      validation_failed: 422
    }.freeze

    class Error < StandardError
      attr_reader :code, :fields

      def initialize(code, message = nil, fields: {})
        raise ArgumentError, "unknown error code #{code}" unless CODES.key?(code)

        @code = code
        @fields = fields
        super(message || code.to_s.tr("_", " "))
      end

      def status = CODES.fetch(code)
    end

    module_function

    def raise!(code, message = nil, fields: {})
      raise Error.new(code, message, fields: fields)
    end

    def invalid!(record)
      raise Error.new(:validation_failed, record.errors.full_messages.to_sentence,
                      fields: record.errors.to_hash.transform_keys(&:to_s))
    end

    def body(error)
      { error: { code: error.code.to_s, message: error.message, fields: error.fields } }
    end
  end
end

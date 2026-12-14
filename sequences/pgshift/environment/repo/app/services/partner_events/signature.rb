require "openssl"

module PartnerEvents
  # Signed deliveries. Each request carries
  #
  #   X-Crateline-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>.<body>" with the endpoint's secret>
  #
  # A partner recomputes v1 over the raw body and refuses a request older than TOLERANCE, so a captured
  # delivery cannot be replayed later. During a secret rotation the feed signs with the new secret only.
  module Signature
    HEADER = "X-Crateline-Signature".freeze
    TOLERANCE = 300 # seconds

    class Invalid < StandardError; end

    module_function

    def header(secret, body, at: Time.now)
      t = at.to_i
      "t=#{t},v1=#{digest(secret, t, body)}"
    end

    def digest(secret, t, body) = OpenSSL::HMAC.hexdigest("SHA256", secret, "#{t}.#{body}")

    # Raises Invalid unless `header` signs `body` with `secret` within TOLERANCE of `now`.
    def verify!(secret, body, header, now: Time.now)
      parts = header.to_s.split(",").to_h { |kv| kv.split("=", 2) }
      t = Integer(parts["t"], exception: false)
      raise Invalid, "no timestamp" unless t
      raise Invalid, "timestamp outside the tolerance" if (now.to_i - t).abs > TOLERANCE

      expected = digest(secret, t, body)
      given = parts["v1"].to_s
      raise Invalid, "signature does not match" unless given.bytesize == expected.bytesize &&
                                                       OpenSSL.fixed_length_secure_compare(given, expected)

      true
    end
  end
end

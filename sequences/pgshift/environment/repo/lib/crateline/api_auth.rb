require "digest"

module Crateline
  # API keys (docs/api.md, "Authentication"): `Authorization: Bearer <token>`. A customer key (ck_...)
  # sees its own customer's data; a staff key (sk_...) sees every customer. Only the token's sha256
  # is stored.
  module ApiAuth
    KINDS = { "ck_" => "customer", "sk_" => "staff" }.freeze

    module_function

    def digest(token)
      Digest::SHA256.hexdigest(token)
    end

    def token_from(header)
      token = header.to_s[/\ABearer\s+(\S+)\z/, 1]
      token if token && KINDS.key?(token[0, 3])
    end

    # Keys are always looked up on the primary, so a key created a moment ago works at once (ADR 0004).
    def authenticate(header)
      token = token_from(header)
      return nil unless token

      ActiveRecord::Base.connected_to(role: :writing) do
        ApiKey.includes(:customer).find_by(token_digest: digest(token))
      end
    end
  end
end

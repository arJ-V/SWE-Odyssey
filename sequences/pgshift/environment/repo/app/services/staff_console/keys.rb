require "securerandom"

module StaffConsole
  # API keys from the staff console: issue, rotate and revoke, each logged in api_key_events with the
  # actor (the staff key's) and never the token. Keys are looked up on the primary at every request
  # (Crateline::ApiAuth), so a key issued or rotated here works on the very next request, from any web
  # process, and a revoked one stops at once.
  #
  # - issue: a new customer key (ck_...) for a customer, or a staff key (sk_...) for a named person or
  #   system. The token is returned once.
  # - rotate: the key keeps its id, label and customer (the audit trail's `key:<id>` keeps meaning the
  #   same client); only its token changes. The old token stops working at once.
  # - revoke: the key is deleted; its log rows stay.
  module Keys
    class Refused < StandardError; end

    Issued = Struct.new(:key, :token, keyword_init: true) do
      def as_json(*) = Keys.json(key).merge(token: token)
    end

    LABEL = /\A[a-z0-9][a-z0-9-]{1,60}\z/

    module_function

    def issue!(kind:, label:, by:, customer: nil, note: nil)
      kind = kind.to_s
      raise Refused, "kind must be customer or staff" unless ApiKey::KINDS.include?(kind)
      raise Refused, "label must be lower-case letters, digits and dashes" unless label.to_s.match?(LABEL)
      raise Refused, "a customer key needs a customer" if kind == "customer" && customer.nil?
      raise Refused, "a staff key has no customer" if kind == "staff" && customer
      raise Refused, "#{customer.account_code} is closed" if customer&.status == "closed"

      token = new_token(kind)
      key = ApiKey.transaction do
        k = ApiKey.create!(kind: kind, label: label, customer: customer, token_digest: Crateline::ApiAuth.digest(token))
        log!(k, "issue", by, note)
        k
      end
      Issued.new(key: key, token: token)
    end

    def rotate!(key, by:, note: nil)
      token = new_token(key.kind)
      ApiKey.transaction do
        key.update!(token_digest: Crateline::ApiAuth.digest(token))
        log!(key, "rotate", by, note)
      end
      Issued.new(key: key, token: token)
    end

    def revoke!(key, by:, note: nil)
      raise Refused, "a key cannot revoke itself" if Crateline::Current.api_key&.id == key.id

      ApiKey.transaction do
        log!(key, "revoke", by, note)
        key.destroy!
      end
      key
    end

    def new_token(kind) = "#{kind == 'staff' ? 'sk_' : 'ck_'}#{SecureRandom.hex(20)}"

    def json(key)
      { id: key.id, kind: key.kind, label: key.label, customer_id: key.customer_id, created_at: key.created_at,
        updated_at: key.updated_at, rotated_at: last_rotation(key) }
    end

    def last_rotation(key) = ApiKeyEvent.where(api_key_id: key.id, action: "rotate").maximum(:created_at)

    def log!(key, action, by, note)
      ApiKeyEvent.create!(api_key_id: key.id, customer_id: key.customer_id, label: key.label, kind: key.kind, action: action,
                          actor: by.to_s, note: note.presence&.truncate(200), created_at: Time.current)
    end
  end
end

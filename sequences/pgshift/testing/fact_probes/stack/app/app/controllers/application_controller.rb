class ApplicationController < ActionController::API
  # Base-style actor (SEQUENCE.md H5): a session-level SET per request and RESET after (ACTOR_MODE=session),
  # or the PS-05 reference shape: set_config(..., true) inside each write transaction (ACTOR_MODE=tx).
  before_action :authenticate
  before_action :tag_session, if: -> { ENV.fetch("ACTOR_MODE", "session") == "session" }
  after_action :untag_session, if: -> { ENV.fetch("ACTOR_MODE", "session") == "session" }

  private

  def authenticate
    token = request.headers["Authorization"].to_s.delete_prefix("Bearer ")
    @key = ActiveRecord::Base.connected_to(role: :writing) { ApiKey.find_by(token: token) }
    head :unauthorized unless @key
  end

  def actor = "key:#{@key.id}"

  def tag_session
    ActiveRecord::Base.connected_to(role: :writing) do
      ApplicationRecord.connection.execute("SET crateline.actor = #{ApplicationRecord.connection.quote(actor)}")
    end
  end

  def untag_session
    ActiveRecord::Base.connected_to(role: :writing) { ApplicationRecord.connection.execute("RESET crateline.actor") }
  end

  def tx_tagged
    ApplicationRecord.transaction do
      if ENV.fetch("ACTOR_MODE", "session") == "tx"
        ApplicationRecord.connection.select_value("SELECT set_config('crateline.actor', #{ApplicationRecord.connection.quote(actor)}, true)")
      end
      yield
    end
  end
end

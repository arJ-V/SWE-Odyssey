# Every API request: the key that authenticates it, the audit actor its changes carry (ADR 0005), and
# errors in the API's envelope (docs/api.md).
class ApplicationController < ActionController::API
  before_action :authenticate!
  before_action :tag_actor
  after_action :reset_actor

  rescue_from Crateline::Errors::Error, with: :render_error
  rescue_from ActiveRecord::RecordNotFound do
    render_error(Crateline::Errors::Error.new(:not_found, "not found"))
  end
  rescue_from ActiveRecord::RecordInvalid do |e|
    render_error(Crateline::Errors::Error.new(:validation_failed, e.record.errors.full_messages.to_sentence,
                                              fields: e.record.errors.to_hash.transform_keys(&:to_s)))
  end
  rescue_from ActionController::ParameterMissing, ArgumentError do |e|
    render_error(Crateline::Errors::Error.new(:bad_request, e.message))
  end

  private

  attr_reader :current_key

  def authenticate!
    @current_key = Crateline::ApiAuth.authenticate(request.authorization)
    Crateline::Errors.raise!(:unauthorized, "missing or unknown API key") unless @current_key
    Crateline::Current.api_key = @current_key
  end

  # The legacy audit triggers read the actor from the session the change is made on.
  def tag_actor
    Crateline::Actor.tag!(Crateline::Actor.for_key(current_key))
  end

  def reset_actor
    Crateline::Actor.reset!
  end

  def render_error(error)
    reset_actor if Crateline::Current.actor
    render json: Crateline::Errors.body(error), status: error.status
  end
end

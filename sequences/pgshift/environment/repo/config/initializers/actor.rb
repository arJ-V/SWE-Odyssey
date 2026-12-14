# The audit actor (ADR 0005): the session setting the legacy audit triggers read the actor from.
# Requests tag `key:<api key id>`, jobs `job:<class>`, backfills `shift:<shift id>`.
Rails.application.config.to_prepare do
  Crateline::Actor.setting = "crateline.actor"
end

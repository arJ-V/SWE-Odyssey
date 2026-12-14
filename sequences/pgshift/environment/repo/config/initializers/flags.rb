# Feature flags (ADR 0006): read config/flags.yml once at boot, so a broken file stops the process
# instead of the first request that asks for a flag.
Rails.application.config.after_initialize do
  Crateline::Flags.declared
end

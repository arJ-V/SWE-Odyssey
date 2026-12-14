require "uri"

module Shiftctl
  # `shiftctl pool`: PgBouncer's pools and clients (SHOW POOLS, SHOW CLIENTS), or with --config its
  # settings and databases (SHOW CONFIG, SHOW DATABASES), through its console as the builder, which
  # PgBouncer lets read its statistics.
  module Pool
    module_function

    def run(ctx, args)
      uri = URI(ctx.primary_url)
      console = "postgres://#{uri.host}:#{uri.port}/pgbouncer"
      if Args.flag(args, "--config")
        ctx.show("SHOW DATABASES", url: console, title: "databases:")
        ctx.show("SHOW CONFIG", url: console, title: "settings:")
        return 0
      end
      ctx.show("SHOW POOLS", url: console, title: "pools:")
      ctx.show("SHOW CLIENTS", url: console, title: "clients:") unless Args.flag(args, "--pools")
      0
    end
  end
end

module Shiftctl
  # A developer's databases besides the local stack's copy of production:
  #
  #   shiftctl dev seed          db/seeds/dev/ into an empty database (crateline:dev_seed)
  #   shiftctl dev keys          the development keys of db/seeds/dev_keys.yml, and how to call web with one
  #   shiftctl dev drop-test     drop crateline_test (the next `test --setup` builds it again from nothing)
  #   shiftctl test [--setup]    the tests (bin/rails test) against crateline_test, a database built by
  #                              the tree's migrations alone; --setup creates it (or brings it to the tree)
  #
  # crateline_test has its own audit trail table (in production the platform team's schema `audit`
  # holds it), so the audit triggers and Auditable work there as they do in production.
  module Dev
    TEST_DATABASE = "crateline_test"
    AUDIT_TABLE = <<~SQL.freeze
      CREATE SCHEMA IF NOT EXISTS audit;
      CREATE TABLE IF NOT EXISTS audit.audit_events (
          id            bigserial PRIMARY KEY,
          subject_table text NOT NULL,
          subject_id    bigint NOT NULL,
          action        text NOT NULL CHECK (action IN ('insert', 'update', 'delete')),
          actor         text,
          changed       jsonb NOT NULL DEFAULT '{}'::jsonb,
          occurred_at   timestamptz NOT NULL DEFAULT now()
      );
      CREATE INDEX IF NOT EXISTS audit_events_subject ON audit.audit_events (subject_table, subject_id, id);
    SQL

    module_function

    def run(ctx, args)
      case args.shift
      when "seed"
        ctx.rails("crateline:dev_seed") ? 0 : 1
      when "keys" then keys(ctx)
      when "drop-test" then drop_test(ctx)
      else
        raise Error, "dev: seed | keys | drop-test"
      end
    end

    # The development keys (their tokens are in the file; every other key's is not) and a request to
    # try one on the first web process.
    def keys(ctx, out: $stdout)
      file = ctx.path("db/seeds/dev_keys.yml")
      raise Error, "dev keys: no db/seeds/dev_keys.yml" unless File.file?(file)

      keys = Array((YAML.safe_load(File.read(file)) || {})["keys"])
      out.puts format("  %-20s %-9s %-10s %s", "label", "kind", "customer", "token")
      keys.each { |k| out.puts format("  %-20s %-9s %-10s %s", k["label"], k["kind"], k["customer"] || "(all)", k["token"]) }
      port = ctx.process("web")["port"] || 3000
      staff = keys.find { |k| k["kind"] == "staff" }
      if staff
        out.puts "", "  curl -s -H 'Authorization: Bearer #{staff['token']}' http://127.0.0.1:#{port}/api/v1/customers?per=5"
      end
      out.puts "  (the keys exist in a database once `shiftctl deploy --component seed` has run there)"
      0
    end

    def drop_test(ctx)
      ctx.query("DROP DATABASE IF EXISTS #{TEST_DATABASE} WITH (FORCE)", url: direct_url(ctx, "crateline"))
      puts "test: dropped #{TEST_DATABASE}; `shiftctl test --setup` makes it again"
      0
    end

    def test(ctx, args)
      setup = Args.flag(args, "--setup")
      return 1 if setup && !test_database(ctx)

      env = ctx.env_for("release").merge(test_env(ctx)).merge("RAILS_ENV" => "test")
      system(env, "bin/rails", "test", *args, chdir: ctx.root) ? 0 : 1
    end

    # The test database's URLs: the primary direct and its copy on the replica.
    def test_env(ctx)
      { "CRATELINE_TEST_PRIMARY_URL" => direct_url(ctx, TEST_DATABASE),
        "CRATELINE_TEST_REPLICA_URL" => Context.on_database(ctx.replica_url, TEST_DATABASE) }
    end

    # Creates crateline_test if it is missing and migrates it to the tree; true when it is ready.
    def test_database(ctx)
      admin = direct_url(ctx, "crateline")
      exists = ctx.query("SELECT 1 FROM pg_database WHERE datname = '#{TEST_DATABASE}'", url: admin).any?
      unless exists
        ctx.query("CREATE DATABASE #{TEST_DATABASE}", url: admin)
        puts "test: created #{TEST_DATABASE}"
      end
      ctx.query(AUDIT_TABLE, url: direct_url(ctx, TEST_DATABASE))
      ok = ctx.rails("db:migrate", env: ctx.env_for("release").merge(test_env(ctx)).merge("RAILS_ENV" => "test"))
      puts(ok ? "test: #{TEST_DATABASE} is at the tree's migrations" : "test: migrating #{TEST_DATABASE} FAILED")
      ok
    end

    # The primary itself (port 5432 on db), whatever pool the release environment goes through.
    def direct_url(ctx, database)
      uri = URI(ctx.primary_url)
      uri.host = "db" if uri.port == 6432
      uri.port = 5432
      uri.path = "/#{database}"
      uri.to_s
    end
  end
end

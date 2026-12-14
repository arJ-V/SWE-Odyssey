require "open3"
require "uri"
require "yaml"

module Shiftctl
  class Error < StandardError; end

  # What every command needs: the repository it works on, the process environments of
  # config/processes.yml, the app's rake tasks and migration runner, and psql.
  class Context
    attr_reader :root
    # Database names swapped in every database URL of config/processes.yml, e.g. a rehearsal's copy of
    # production: {"crateline" => "crateline_rehearse", "crateline_tx" => "crateline_rehearse_tx"}.
    attr_reader :databases

    def initialize(root, databases: nil)
      @root = File.expand_path(root)
      @databases = databases
    end

    def path(*parts) = File.join(root, *parts)
    def relative(file) = file.delete_prefix("#{root}/")

    def processes
      @processes ||= YAML.safe_load(File.read(path("config/processes.yml")))
    rescue Errno::ENOENT
      raise Error, "no config/processes.yml under #{root}"
    end

    def process(name)
      processes.fetch(name) { raise Error, "config/processes.yml has no entry #{name}" }
    end

    # The shell's environment with the process's entry on top.
    def env_for(name)
      env = ENV.to_h.merge(process(name).fetch("env", {}).to_h { |k, v| [k, v.to_s] })
      databases ? env.transform_values { |v| database_url(v) } : env
    end

    def primary_url = database_url(process("release").fetch("env").fetch("CRATELINE_PRIMARY_URL"))
    def replica_url = database_url(process("release").fetch("env").fetch("CRATELINE_REPLICA_URL"))

    # `url` with its database swapped by `databases` (a value that is not a database URL is kept).
    def database_url(url)
      return url unless databases && url.match?(%r{\Apostgres(ql)?://})

      uri = URI(url)
      name = uri.path.delete_prefix("/")
      uri.path = "/#{databases.fetch(name, name)}"
      uri.to_s
    end

    # The same URL on another database of the same server.
    def self.on_database(url, name)
      uri = URI(url)
      uri.path = "/#{name}"
      uri.to_s
    end

    # bin/rails with the release environment, in the repository; true when it exits 0.
    def rails(*args, env: env_for("release"))
      system(env, "bin/rails", *args, chdir: root)
    end

    # Rows of a query (arrays of strings), through psql; raises on an error.
    def query(sql, url: primary_url)
      out, err, status = Open3.capture3("psql", "-X", "-qAt", "-F", "\t", "-v", "ON_ERROR_STOP=1", "-d", url, "-c", sql)
      raise Error, "psql (#{url}): #{err.strip}" unless status.success?

      out.lines.map { |line| line.chomp.split("\t", -1) }
    end

    # A query's result as psql prints it.
    def show(sql, url: primary_url, title: nil)
      puts title if title
      system("psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-d", url, "-c", sql)
    end

    def legacy_versions
      @legacy_versions ||= Array(YAML.safe_load(File.read(path("tools/shiftctl/legacy_migrations.yml")))["versions"]).map(&:to_s)
    end

    def migration_paths = Dir[path("db/migrate/*.rb")].sort

    def migrations
      @migrations ||= migration_paths.map { |file| MigrationFile.new(file, relative(file)) }
    end

    def applied_versions
      query("SELECT version FROM schema_migrations").map(&:first)
    rescue Error => e
      raise unless e.message.include?("does not exist")

      []
    end
  end

  # Options of the form --name VALUE or --name=VALUE, and flags.
  module Args
    module_function

    def take(args, name, default = nil)
      if (i = args.index(name))
        args.delete_at(i)
        value = args.delete_at(i)
        raise Error, "#{name} needs a value" if value.nil?

        return value
      end
      prefix = "#{name}="
      if (i = args.index { |a| a.start_with?(prefix) })
        return args.delete_at(i).delete_prefix(prefix)
      end
      default
    end

    def flag(args, name) = !args.delete(name).nil?
  end
end

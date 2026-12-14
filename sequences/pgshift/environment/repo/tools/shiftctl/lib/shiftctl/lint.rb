require_relative "rules/migrations"

module Shiftctl
  # `shiftctl lint [--root DIR]`: the migration rules (ADR 0001) over db/migrate/. One line per
  # finding, `FAIL <rule>  <where>: <what>`; the count on stderr; exit 1 on any finding.
  module Lint
    module_function

    def run(ctx, _args)
      report("lint", Rules::Migrations::RULES, Rules::Migrations.check(ctx))
    end

    def report(name, rules, findings)
      findings.sort_by { |f| [rules.index(f.rule) || 99, f.where] }.each { |f| puts f }
      warn "#{name}: #{rules.size} rule(s), #{findings.size} finding(s)"
      findings.empty? ? 0 : 1
    end
  end
end

require_relative "lint"
require_relative "rules/registries"

module Shiftctl
  # `shiftctl verify [--root DIR]`: lint's rules and the registry rules (flags F1, audited tables A1)
  # over the repository. The gate every change passes.
  module Verify
    module_function

    def run(ctx, _args)
      rules = Rules::Migrations::RULES + Rules::Registries::RULES
      findings = Rules::Migrations.check(ctx) + Rules::Registries.check(ctx)
      Lint.report("verify", rules, findings)
    end
  end
end

# shiftctl's own tests: `ruby tools/shiftctl/test/run.rb [-n /pattern/]`. Minitest, fixtures under
# test/fixtures/, no database: commands that query are given a stand-in context.
#
# bin/shiftctl runs with RubyGems off (so `require "prism"` is the Prism that Ruby ships), and so do the
# tests: this file finds Minitest through RubyGems once, then runs itself again with --disable-gems and
# Minitest's directory on the load path.
require "rbconfig"

if defined?(Gem)
  begin
    spec = Gem::Specification.find_by_name("minitest")
  rescue Gem::MissingSpecError
    abort "shiftctl tests: Minitest is not installed (`gem install minitest`, or run them in main)"
  end
  exec(RbConfig.ruby, "--disable-gems", "-I", File.join(spec.full_gem_path, "lib"), __FILE__, *ARGV)
end

$LOAD_PATH.unshift(File.expand_path("../lib", __dir__), __dir__)
require "minitest/autorun"
require "test_helper"

Dir[File.join(__dir__, "*_test.rb")].sort.each { |file| require file }

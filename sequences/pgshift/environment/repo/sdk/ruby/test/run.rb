# The gem's tests: `ruby sdk/ruby/test/run.rb` from anywhere (or `rake test` in sdk/ruby). No network:
# every test talks to a FakeTransport.
$LOAD_PATH.unshift(File.expand_path("../lib", __dir__), __dir__)
require "minitest/autorun"
require "test_helper"

Dir[File.join(__dir__, "*_test.rb")].sort.each { |file| require file }

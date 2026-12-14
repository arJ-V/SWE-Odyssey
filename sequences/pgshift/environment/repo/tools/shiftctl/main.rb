# shiftctl, the house tool (README.md, "shiftctl"). bin/shiftctl runs this file with
# `ruby --disable-gems`: it loads no gem, never boots Rails, and parses migrations with the Prism that
# Ruby ships. Commands that change the database run the app's own rake tasks and migration runner.
$LOAD_PATH.unshift(File.join(__dir__, "lib"))
require "shiftctl/cli"

exit Shiftctl::CLI.new(ARGV.dup, root: File.expand_path("../..", __dir__)).run

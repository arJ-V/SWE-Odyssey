ENV["BUNDLE_GEMFILE"] ||= "/app/Gemfile"
require "bundler/setup"
require "bootsnap/setup" if ENV["BOOTSNAP"] == "1"

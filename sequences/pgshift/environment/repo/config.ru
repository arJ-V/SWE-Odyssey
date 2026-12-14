# Rack entry point for Puma (config/puma.rb).
require_relative "config/environment"

run Rails.application
Rails.application.load_server

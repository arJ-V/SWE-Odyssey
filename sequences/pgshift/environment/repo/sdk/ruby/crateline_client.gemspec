require_relative "lib/crateline_client/version"

Gem::Specification.new do |spec|
  spec.name = "crateline_client"
  spec.version = CratelineClient::VERSION
  spec.summary = "The Crateline wholesale ordering API from Ruby"
  spec.description = "Orders, invoices, products and customers through the Crateline API v1, for partners " \
                     "who integrate in Ruby. Plain Ruby: net/http and json, no runtime dependencies."
  spec.authors = ["Crateline ordering team"]
  spec.license = "Nonstandard"
  spec.required_ruby_version = ">= 3.2"

  spec.files = Dir["lib/**/*.rb"] + %w[README.md CHANGELOG.md docs/partner-api.md crateline_client.gemspec]
  spec.require_paths = ["lib"]

  spec.add_development_dependency "minitest", ">= 5.20"
  spec.add_development_dependency "rake", ">= 13.0"
  spec.metadata["rubygems_mfa_required"] = "true"
end

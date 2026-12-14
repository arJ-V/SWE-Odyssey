module Api
  module V1
    class HealthController < ApplicationController
      skip_before_action :authenticate!, :tag_actor
      skip_after_action :reset_actor

      def show
        version = ActiveRecord::Base.connected_to(role: :writing) do
          ApplicationRecord.connection.select_value("SELECT max(version) FROM schema_migrations")
        end
        render json: { data: { status: "ok", schema_version: version } }
      end
    end
  end
end

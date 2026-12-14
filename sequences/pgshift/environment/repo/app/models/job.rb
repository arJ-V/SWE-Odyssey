# A queued job for the worker (bin/worker, Crateline::JobRunner).
class Job < ApplicationRecord
  STATUSES = %w[queued running done failed].freeze

  validates :job_class, presence: true
  validates :status, inclusion: { in: STATUSES }
end

class Widget < ApplicationRecord
  include Auditable

  def label_shown? = Crateline::Flags.enabled?(:widget_labels, self)
end

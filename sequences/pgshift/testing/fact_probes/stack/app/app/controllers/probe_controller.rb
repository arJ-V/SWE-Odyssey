class ProbeController < ActionController::API
  # P1: which role and database served the request (no authentication; the key is the header).
  def role
    render json: { role: ActiveRecord::Base.current_role.to_s,
                   prevent_writes: ActiveRecord::Base.current_preventing_writes,
                   in_recovery: ApplicationRecord.connection.select_value("select pg_is_in_recovery()") }
  end

  def write_in_get
    Order.where(id: params[:id]).update_all(note: "x")
    render json: { ok: true }
  rescue => e
    render json: { error: e.class.name, message: e.message.lines.first.to_s.strip }, status: 500
  end

  def forced_reading
    r = ActiveRecord::Base.connected_to(role: :reading) { ApplicationRecord.connection.select_value("select pg_is_in_recovery()") }
    render json: { in_recovery: r }
  end

  def forced_writing_stamp
    ActiveRecord::Base.connected_to(role: :writing) { Order.where(id: params[:id]).update_all(note: "stamp") }
    render json: { ok: true }
  rescue => e
    render json: { error: e.class.name, message: e.message.lines.first.to_s.strip }, status: 500
  end
end

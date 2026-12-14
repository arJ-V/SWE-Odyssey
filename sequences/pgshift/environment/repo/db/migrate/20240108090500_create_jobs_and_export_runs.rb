class CreateJobsAndExportRuns < ActiveRecord::Migration[7.1]
  def change
    create_table :jobs do |t|
      t.string :job_class, null: false
      t.jsonb :arguments, null: false, default: {}
      t.string :status, null: false, default: "queued"
      t.datetime :run_at, null: false
      t.integer :attempts, null: false, default: 0
      t.string :locked_by
      t.datetime :locked_at
      t.datetime :finished_at
      t.text :last_error
      t.timestamps
    end
    add_index :jobs, %i[status run_at]

    create_table :export_runs do |t|
      t.string :month, null: false
      t.string :status, null: false
      t.integer :statements, null: false, default: 0
      t.datetime :started_at, null: false
      t.datetime :finished_at
      t.string :output_dir
      t.string :runner
      t.timestamps
    end
  end
end

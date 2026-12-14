# Raw SQL, several statements in one step; a comment with a ; in it; a function body with semicolons.
class WidgetSql < Shift::SafeMigration
  shift "0104-widget-sql"
  phase :expand

  def up
    execute <<~SQL
      -- one; two
      CREATE OR REPLACE FUNCTION widgets_touch() RETURNS trigger LANGUAGE plpgsql AS $$
      BEGIN
        NEW.updated_at := now();
        RETURN NEW;
      END $$;
      CREATE TRIGGER widgets_touch BEFORE UPDATE ON widgets FOR EACH ROW EXECUTE FUNCTION widgets_touch();
      ALTER TABLE bins ADD CONSTRAINT bins_widget_fk FOREIGN KEY (widget_id) REFERENCES widgets (id) NOT VALID;
      COMMENT ON COLUMN widgets.label IS 'what the floor calls it';
    SQL
    execute "ALTER TABLE bins VALIDATE CONSTRAINT bins_widget_fk"
  end
end

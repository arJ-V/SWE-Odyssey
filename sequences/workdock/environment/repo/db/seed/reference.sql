-- Reference data: tables the application reads and nobody edits in the app. Idempotent; run by
-- `bin/dockctl deploy --component seed`. Workspace data never goes here: production holds it, and a
-- change to it ships as a migration (docs/runbooks/migrations.md).
INSERT INTO label_colors (name, hex, position) VALUES
    ('slate', '#8892a0', 1),
    ('red', '#d1453b', 2),
    ('orange', '#e8710a', 3),
    ('amber', '#f9ab00', 4),
    ('green', '#188038', 5),
    ('teal', '#129eaf', 6),
    ('blue', '#1a73e8', 7),
    ('indigo', '#5b5fc7', 8),
    ('violet', '#7c5cc4', 9),
    ('pink', '#d01884', 10),
    ('brown', '#8d6e63', 11),
    ('grey', '#5f6368', 12)
ON CONFLICT (name) DO UPDATE SET hex = excluded.hex, position = excluded.position;

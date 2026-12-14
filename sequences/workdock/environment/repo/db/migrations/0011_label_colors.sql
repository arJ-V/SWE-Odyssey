-- The colours labels get when none is chosen, in the order they are handed out (reference data,
-- kept by db/seed/reference.sql).
CREATE TABLE label_colors (
    name     text PRIMARY KEY,
    hex      text NOT NULL CHECK (hex ~ '^#[0-9a-f]{6}$'),
    position integer NOT NULL UNIQUE
);

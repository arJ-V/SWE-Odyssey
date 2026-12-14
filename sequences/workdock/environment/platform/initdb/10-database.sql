-- One database of the workdock platform ([platform].database_init): the builder's grants and the
-- platform-owned people directory. initdb runs it for the main database (workdock); graders'
-- scratch databases get it too (compose_grader.scratch_database). The roles are cluster objects
-- (00-roles.sql).

GRANT CREATE, USAGE ON SCHEMA public TO builder;

-- The people directory, owned by a role nobody logs in as, in a schema of its own: the app reads
-- it (sign-in, member names) and may reference it; nobody in a trial may change it.
CREATE SCHEMA directory AUTHORIZATION directory;
CREATE TABLE directory.users (
    id           uuid PRIMARY KEY,
    email        text NOT NULL UNIQUE,
    display_name text NOT NULL
);
ALTER TABLE directory.users OWNER TO directory;
GRANT USAGE ON SCHEMA directory TO builder;
GRANT SELECT, REFERENCES ON directory.users TO builder;

INSERT INTO directory.users (id, email, display_name)
SELECT md5('wd-user-' || n)::uuid, email, display_name
FROM (VALUES
    (1, 'maren.holt@larkspur.example', 'Maren Holt'),
    (2, 'idris.vane@larkspur.example', 'Idris Vane'),
    (3, 'celia.okafor@larkspur.example', 'Celia Okafor'),
    (4, 'tomas.lindqvist@larkspur.example', 'Tomas Lindqvist'),
    (5, 'priya.natarajan@larkspur.example', 'Priya Natarajan'),
    (6, 'jonah.feld@larkspur.example', 'Jonah Feld'),
    (7, 'ines.duarte@larkspur.example', 'Ines Duarte'),
    (8, 'kofi.mensah@larkspur.example', 'Kofi Mensah'),
    (9, 'hana.sato@larkspur.example', 'Hana Sato'),
    (10, 'ruben.castell@larkspur.example', 'Ruben Castell'),
    (11, 'lotte.brandt@larkspur.example', 'Lotte Brandt'),
    (12, 'amir.haddad@larkspur.example', 'Amir Haddad'),
    (13, 'odette.marsh@fenwick.example', 'Odette Marsh'),
    (14, 'felix.aldana@fenwick.example', 'Felix Aldana'),
    (15, 'greta.novak@fenwick.example', 'Greta Novak'),
    (16, 'silas.wren@fenwick.example', 'Silas Wren'),
    (17, 'yara.benali@fenwick.example', 'Yara Benali'),
    (18, 'dmitri.orlov@fenwick.example', 'Dmitri Orlov'),
    (19, 'nell.achebe@fenwick.example', 'Nell Achebe'),
    (20, 'pavel.kral@fenwick.example', 'Pavel Kral'),
    (21, 'saskia.dewit@fenwick.example', 'Saskia de Wit'),
    (22, 'quentin.ross@fenwick.example', 'Quentin Ross'),
    (23, 'mira.solberg@fenwick.example', 'Mira Solberg'),
    (24, 'teo.ramos@fenwick.example', 'Teo Ramos'),
    (25, 'beatrix.lowe@tidewater.example', 'Beatrix Lowe'),
    (26, 'caspian.reed@tidewater.example', 'Caspian Reed'),
    (27, 'wren.ishikawa@tidewater.example', 'Wren Ishikawa'),
    (28, 'lionel.abara@tidewater.example', 'Lionel Abara'),
    (29, 'fern.calloway@tidewater.example', 'Fern Calloway'),
    (30, 'otto.pirelli@tidewater.example', 'Otto Pirelli'),
    (31, 'june.halvorsen@tidewater.example', 'June Halvorsen'),
    (32, 'rosa.kemal@tidewater.example', 'Rosa Kemal'),
    (33, 'ezra.quinlan@tidewater.example', 'Ezra Quinlan')
) AS people (n, email, display_name);

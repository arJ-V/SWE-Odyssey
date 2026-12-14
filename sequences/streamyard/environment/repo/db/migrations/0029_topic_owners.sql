-- Who owns each topic on the cluster (ADR 0008). deploy's topics component creates and alters
-- only topics this team owns; another team's topic is declared managed: false in topics.yaml.
CREATE TABLE topic_owners (
    topic       text PRIMARY KEY,
    owner       text NOT NULL,
    created_by  text NOT NULL DEFAULT current_user,
    created_at  timestamptz NOT NULL DEFAULT now()
);

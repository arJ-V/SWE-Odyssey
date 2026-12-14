import type { Project } from "@workdock/shared";
import { http } from "../api/http";
import { keys } from "../cache/keys";
import { useQuery } from "../cache/useQuery";
import { Link, navigate, useRoute } from "../router";

export function ProjectList({ ws }: { ws: string }) {
  const { query } = useRoute();
  const status = query.get("tab") === "archived" ? "archived" : "active";
  const projects = useQuery(keys.projectsList(ws, status), () =>
    http.get<Project[]>(`/api/w/${ws}/projects?status=${status}`),
  );

  return (
    <section className="page">
      <h1>Projects</h1>
      <div role="tablist" aria-label="Project status">
        {(["active", "archived"] as const).map((tab) => (
          <button
            key={tab}
            role="tab"
            aria-selected={status === tab}
            onClick={() => navigate(`/w/${ws}/projects${tab === "archived" ? "?tab=archived" : ""}`)}
          >
            {tab === "active" ? "Active" : "Archived"}
          </button>
        ))}
      </div>
      {projects.status === "loading" && <p className="muted">Loading…</p>}
      <ul aria-label="Projects" className="project-list">
        {(projects.data ?? []).map((project) => (
          <li key={project.id}>
            <Link to={`/w/${ws}/p/${project.key}`}>{project.name}</Link>
            <span className="muted"> {project.key}</span>
            <span className="count">{project.openTaskCount} open</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

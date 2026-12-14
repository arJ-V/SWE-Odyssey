import type { Project } from "@workdock/shared";
import { http } from "../api/http";
import { keys } from "../cache/keys";
import { useQuery } from "../cache/useQuery";
import { Link } from "../router";

export function Sidebar({ ws, current }: { ws: string; current?: string }) {
  const projects = useQuery(keys.projectsList(ws, "active"), () =>
    http.get<Project[]>(`/api/w/${ws}/projects?status=active`),
  );
  return (
    <nav aria-label="Workspace" className="sidebar">
      <h2>Projects</h2>
      <ul aria-label="Active projects">
        {(projects.data ?? []).map((project) => (
          <li key={project.id} className={project.key === current ? "current" : undefined}>
            <Link to={`/w/${ws}/p/${project.key}`}>{project.name}</Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}

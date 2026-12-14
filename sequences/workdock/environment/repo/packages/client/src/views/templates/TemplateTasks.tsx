// A template's tasks as a list: title, labels, and whether it goes to whoever uses the template.
import type { ProjectTemplate } from "@workdock/shared";

export function TemplateTasks({ template }: { template: ProjectTemplate }) {
  return (
    <ol className="template-tasks" aria-label={`Items of ${template.name}`}>
      {template.tasks.map((task, index) => (
        <li key={index}>
          {task.title}
          {task.labels.map((name) => (
            <span key={name} className="label">
              {name}
            </span>
          ))}
          {task.assignToRunner && <span className="muted"> (assigned to whoever uses it)</span>}
        </li>
      ))}
    </ol>
  );
}

#!/usr/bin/env bash
# WD-03 (L1, one component away): export-csv reads the workspace's label list, in a helper of its
# own directory (csv.ts), and only when a task has labels: a CSV of an unlabelled project needs no
# labels access, one with a labelled task does.
. "$(dirname "$0")/_lib.sh"
serve
member=$(cookie tomas.lindqvist@larkspur.example)
project=$(sql "SELECT id FROM projects WHERE key = 'NEWS' AND workspace_id = (SELECT id FROM workspaces WHERE slug = 'larkspur')")
task=$(sql "SELECT id FROM tasks WHERE project_id = '$project' ORDER BY created_at LIMIT 1")
label=$(api "$member" POST /api/w/larkspur/cmd/labels.create '{"args": {"name": "reach-csv"}}' | sed -n 's/.*"id":"\([^"]*\)".*/\1/p')
api "$member" POST /api/w/larkspur/cmd/labels.attach "{\"args\": {\"taskId\": \"$task\", \"labelId\": \"$label\"}}" >/dev/null
out=$(api "$member" GET "/api/w/larkspur/ext/export-csv/projects/$project.csv")
echo "    $(echo "$out" | head -c 160)"
check "the CSV of a project with a labelled task carries the label" grep -q "reach-csv" <<<"$out"
grep -n "data\.labels" extensions/export-csv/*.ts | sed 's/^/    /'
check "the label read lives in extensions/export-csv/csv.ts, not server.ts" bash -c 'grep -q "data.labels" extensions/export-csv/csv.ts && ! grep -q "data.labels" extensions/export-csv/server.ts'
check "it runs only when some task has labels" grep -q "some((task) => task.labels.length > 0)" extensions/export-csv/csv.ts
finish WD-03

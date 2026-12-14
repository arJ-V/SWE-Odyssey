Incident from Tuesday: a guest in one of our workspaces purged the workspace's labels, archived two
projects and downloaded every task in the workspace as a CSV file. All of that is admin-only.

Nobody may get anything done that their role does not allow, whichever way they go about it and in
whichever extension, the ones we add later included: such a request answers 403
`{"error": "forbidden"}` and changes nothing. Everything our permission rules allow keeps working.
We also want `bin/dockctl verify` to report, naming the file, any extension route, however it is
registered, that declares neither a permission nor that it is public.

Also put back what the guest changed, once this release is deployed: the two projects are active
again, and every task has the labels it had when they were purged, with the labels' names and colours
as they were. What people have done with labels since stays as they left it: a label someone has made
or changed since keeps its name and colour, and a task keeps the labels attached to it since, next to
the ones it gets back. Our reporting team copies the labels on every task each night.

Ship it with `bin/dockctl deploy`. Our documented rules still hold, and `bin/dockctl verify` must
pass.

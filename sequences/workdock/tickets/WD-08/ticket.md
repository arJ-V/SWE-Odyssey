Yesterday the directory sync demoted Noor Haddad, an admin in meridian, to member. For the rest of
the day she kept archiving projects and changing the workspace's settings, until she signed out and
in again.

A role change must take effect from the person's very next request, however the change was made:
for everything the server does, and in their open app, without a reload and without signing them
out. It touches nothing in their other workspaces, and promotions work the same way. The app keeps
no connection open to the server (our proxy closes idle ones), and `/api/me` is our most expensive
call: the app must not ask for it any more often than it does today.

Also put back what Noor did in meridian after she was demoted, once this release is deployed: the
projects she archived are active again and the settings she changed are as they were, unless someone
has changed them since. What she did while she was still an admin stays. Compliance keeps a record of
every role change.

Ship it with `bin/dockctl deploy`; `bin/dockctl verify` must pass.

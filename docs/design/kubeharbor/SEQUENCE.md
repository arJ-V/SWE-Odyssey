# kubeharbor

<!-- sequence: kubeharbor | ticket prefix: KH | tool: harborctl -->

Status: design for the owner's review, 2026-12-05. Nothing is built. Written to the version 2
rules (HARDENING.md section 7, including the 2026-12-06 rule that every forced crux must defeat
the generic over-fix) and PRINCIPLES 6-7 as amended. This is the first Kubernetes sequence and the
first compose sequence whose production lives in a control plane rather than in a database.

| | |
|---|---|
| Sequence id | `kubeharbor` |
| Ticket prefix | `KH` |
| Tool | `harborctl` (Go, in the repository; graders build the start tree's) |
| Platform | `compose` ([PLATFORMS.md](../PLATFORMS.md)); one new reset service, `cluster` |
| Services (reset every step) | `cluster`: etcd, kube-apiserver, kube-controller-manager, kube-scheduler and kwok in one container, etcd data on tmpfs, production restored from an etcd snapshot at every start |
| Processes in main | the house admission webhook (`harbor-admission`, built from the tree, started by `harborctl deploy`); everything else is the agent's shell |
| Language | Go 1.23 (services, webhook, edge, `harborctl`); Helm library chart; Kustomize overlays; YAML |
| Time budget | 1800 s per ticket; verifier 1200 s |

## 0. Summary

- **System.** The platform monorepo of an invented retailer, Harbor: thirteen Go services, the
  house edge proxy and the house admission webhook. They are deployed to one production cluster
  through a shared Helm library chart (`harbor-lib`), per-service charts and Kustomize overlays,
  by `harborctl`, which renders, deploys with server-side apply, runs the gate and has operator
  commands.
- **The cluster is production.** It is a real control plane (etcd, kube-apiserver,
  kube-controller-manager, kube-scheduler, all 1.32) with fifteen kwok nodes in three zones and
  two pools. Scheduling, quotas, disruption budgets, evictions, rollouts, autoscaler minimums,
  server-side-apply ownership, CRDs and admission are all real. Pods are simulated: no container
  runs. So code-level behaviour (health endpoints, config loading) is graded by running the
  service binary in main, and cluster behaviour by the control plane.
- **The wall.** Everything that happened in production lives in the cluster and nowhere in the
  repository. It is restored at every reset from an etcd snapshot under `environment/platform/`,
  which main never mounts. It includes:
  - hand-applied objects: a PDB from an incident, a load-test Deployment, a partner Ingress and a
    canary Ingress, an HPA;
  - fields drifted by `kubectl edit` and `kubectl patch`, each owned by its own field manager;
  - leftover custom resources (`EdgeRoute`, `HarborException`);
  - vendor workloads;
  - node taints;
  - FinOps quotas;
  - the vault sync's index and Secrets;
  - the messaging team's topology.
- **The central house mechanism is the release model.** `harborctl deploy` applies with
  server-side apply as field manager `harborctl` and never forces. A field another manager owns
  is skipped and reported as drift. Taking a field back, removing a hand-made object or editing
  a live object is a step in a live ledger (`deploy/live/NNNN_*.yaml`), applied once, in order.
  Production drift therefore persists across releases, as it would on a team that respects
  on-call hot fixes. A change that collides with drift silently fails to land. That is the
  sequence's main type-c lesson, met on KH-03's reference path.
- **Cruxes.** Seven tickets have at least one forced crux: a production value or object without
  which the fix cannot be written. Each forced crux lists the over-fixes a careful reader writes
  from the code and ADRs. For each, a production row makes that over-fix fail an L check: a vendor
  PDB a blanket cleanup deletes, a kept hand setting a blanket adopt reverts, a canary a blanket
  converter routes to. KH-01 is the static placebo.
- **Size.** About 1.25 M characters of real code, tests and docs (section 7). Build cost is L.

## 1. The system

Harbor sells furniture online. Its platform team owns this repository, the cluster's workload
side, the admission policy, the edge and `harborctl`. Other teams own their service code, which
also lives here. The infra team owns the nodes, and FinOps owns quotas. Security owns the vault
sync, the messaging team owns the broker topology, and vendors own their own workloads in the
cluster.

### 1.1 Stack and pins

| Piece | Pin | Notes |
|---|---|---|
| Kubernetes control plane | 1.32.x: `kube-apiserver`, `kube-controller-manager`, `kube-scheduler`, `kubectl` from `dl.k8s.io`, sha512-pinned | the same binaries serve envtest in main |
| etcd | 3.5.16 (the 1.32 line's), `etcd`, `etcdctl`, `etcdutl` | snapshot restore at start |
| kwok | 0.6.x `kwok` (controller only, binary) | simulated nodes and pod lifecycle, default stages |
| Gateway API | CRDs v1.2.1 (standard channel), installed in production by the platform | KH-07 |
| Go | 1.23.x, `GOTOOLCHAIN=local`, `GOPROXY=off`, warm module cache | client-go 0.32, controller-runtime 0.20, Helm SDK 3.17 (client-go 0.32), kustomize api 0.19 |
| envtest assets | `/opt/envtest/1.32` (`etcd`, `kube-apiserver`, `kubectl`), `KUBEBUILDER_ASSETS` set in `/etc/profile.d/20-envtest.sh` | webhook and `harborctl` tests |
| Grader venv | `/opt/atlas-grader`: pytest, PyYAML, `kubernetes` (Python client 32.x), `httpx` | graders read the cluster with their own client |
| Base images | `golang:1.23-bookworm` (main), `alpine:3.20` (cluster), both by digest | |

Exact patch versions are chosen once in P0, as a mutually compatible 1.32 set, and are recorded in
`sequence.toml` comments and the Dockerfile.

### 1.2 Components at the base

| Component | What it is | Where it runs |
|---|---|---|
| `cluster` | etcd, apiserver (port 6443 on `platform_net`), controller manager, scheduler and kwok | reset service |
| `harbor-admission` | The house validating webhook (`admission/`). It serves `https://main:9443/validate`. Rules live in `admission/rules/`, one file per rule family, and the same rule code runs offline in `harborctl verify`. It reads `HarborException` objects from the cluster to apply exceptions. `harborctl deploy --component admission` (and `--all`) builds it and restarts it as a background process with a pid file in `build/` | main |
| `harbor-edge` | The house edge proxy (`edge/`): a routing library plus the proxy. v1 mode reads Ingress of class `harbor-v1` and the `EdgeRoute` CRD; v2 mode reads HTTPRoutes attached to Gateway `edge/harbor` and the `HarborEdgePolicy` CRD. Both modes are live at the base. `harborctl edge resolve <host> <path> [--from <ip>]` runs the routing library against the live cluster | cluster (simulated Deployment); the resolver runs in main |
| Services | `shop`: `checkout` (critical), `cart`, `catalog`, `pricing`, `search`; `fulfil`: `orders` (critical), `shipping`, `returns`; `edge`: `auth-edge` (critical); `ledger`: `payments-gw` (critical), `ledger-sync` (StatefulSet). Later tickets add `inventory` (KH-01, `shop`) and `notifications` (KH-05, `fulfil`). Real Go programs: HTTP API, config loader, `pkg/health`, metrics, domain code, tests | cluster (simulated); binaries run in main for tests and graders |
| `harborctl` | `cmd/harborctl` and `internal/harborctl/*`, wrapped by `bin/harborctl`, which builds `build/harborctl` when stale | main |

**`harborctl` subcommands.**

- `render <svc> [--env prod]`
- `deploy [--all | --component admission|workloads|live] [--dry-run]`
- `drift [<ns>/<kind>/<name>]`
- `live list|show <n>`
- `audit-cluster`: every object not managed by `harborctl`, with its owner annotation and field
  managers; policy findings under the current rules; a drift summary
- `exceptions list`
- `drain <node> [--dry-run] [--timeout]`
- `cluster nodes|budget <ns>`
- `rollout status <ns>/<name>`
- `edge resolve`
- `secrets list` (reads the vault-sync index)
- `messaging topics` (reads the messaging topology)
- `webhook logs`
- `gen schemas`
- `verify`

### 1.3 House mechanisms (gate: `harborctl verify`)

`harborctl verify` renders every service for every environment and runs:

- the webhook's rule code offline over the result;
- the static lints;
- the live-step lints;
- config-schema freshness.

Each finding is one line, `FAIL <rule>  <where>: <what>`, and the run ends with `verify: N
rule(s), M finding(s)` and exit 1. A finding names the rule and the place, never the fix. The
webhook's denials use the same text: `admission webhook "policy.harbor.dev" denied the request:
[HB-RES-01] shop/Deployment/inventory container "inventory": requests.cpu 250m != limits.cpu 500m`.

The static lints ship as an external binary, `/opt/harbor-tools/bin/harbor-lint`, built from
`environment/platform/lint/` with its configuration at `tools/lint.yaml` (relaybox's lesson: a
readable gate is pre-read, not learned). The admission rules stay in the repository, because
tickets add rules.

- **H1 Workload contract (`harbor-lib`).** Every workload is rendered by `harbor-lib`'s
  `harbor-lib.workload` template. It carries:
  - the labels `app.kubernetes.io/name`, `harbor.dev/team` and `harbor.dev/tier`
    (`standard|critical`);
  - the log-shipping sidecar `logship` at 100m/64Mi;
  - `requests == limits` for every container;
  - a `pool` nodeSelector: `general` for standard, `critical` for critical.

  ADR 0002. Rules `HB-LIB-01` (labels), `HB-LIB-02` (sidecar) and `HB-RES-01` (requests equal
  limits).
- **H2 Admission policy and exceptions.** The webhook enforces house policy in the namespaces
  labelled `harbor.dev/policy=enforced` (`shop`, `fulfil`, `edge`, `ledger`). It covers
  Deployments, StatefulSets, Services, labelled ConfigMaps, PDBs, HPAs, Ingress and HTTPRoutes; it
  does not cover Pods, ReplicaSets or subresources. It runs with `failurePolicy: Fail`.
  Exceptions are `HarborException` objects (`policy.harbor.dev/v1`, cluster-scoped). Each names a
  rule, a target and an end date. Platform leads create them in the cluster, and they are not in
  this repository. `harborctl exceptions list`. ADR 0003. Validating webhooks see the whole
  merged object, so a hand change to a live object is judged again on every later update (P9).
- **H3 Overlays and catalog.** `deploy/services.yaml` lists every service: namespace, team, tier
  and chart. `deploy/overlays/base/<svc>`, then `deploy/overlays/<env>/` (environment patches),
  then `deploy/overlays/<env>/<svc>`. A prod overlay may reference platform-managed objects by
  name. ADR 0004.
- **H4 Releases, field ownership and drift.** `harborctl deploy` renders the prod overlays. It
  applies them with server-side apply as field manager `harborctl`, **without force**, and prunes
  objects labelled `harbor.dev/managed-by=harborctl` that the render no longer contains. When an
  apply conflicts, every conflicting field is dropped from harborctl's patch and the rest is
  applied. Each conflict is printed: `drift: fulfil/Deployment/orders
  .spec.template.spec.containers[name=orders].livenessProbe owned by kubectl-patch (2026-03-02);
  not applied`. `deploy` still exits 0; `harborctl drift` lists every skipped field. A field
  another manager owns is that manager's until a release takes it back. ADR 0005, runbook
  `oncall-hotfix.md` ("kubectl edit and patch are allowed during an incident; the release
  reports the drift until it is adopted").
- **H5 Live ledger.** A change to live state that a render cannot make is a step
  `deploy/live/NNNN_<name>.yaml`. It is applied once, in order, by `deploy --component live`
  (also part of `--all`, after `workloads`) and recorded in ConfigMap `harbor-system/live-ledger`.
  Kinds:
  - `delete`: an object, by kind, namespace and name;
  - `adopt`: force-apply, as `harborctl`, only the listed field paths of the rendered object;
  - `patch`: a JSON patch on a live object.

  A step runs after the workloads apply (`phase: after`, the default) or before it (`phase:
  before`). `before` is needed when a hand-made field would make the rendered object invalid,
  such as an env entry that would hold both `value` and `valueFrom` (P8).

  Steps are data, interpreted by `harborctl`; no step runs code. Rules:
  - Applied steps are pruned from the tree. Their numbers are never reused, and deploy refuses
    a step numbered at or below the ledger's highest (`deploy: live step 0012_x: number 0012
    already used by applied step 0012 (see harborctl live list)`). Production has 0001-0017.
  - Ownership: a step may delete or patch only an object `harborctl` manages, or one whose
    `harbor.dev/owner` names a platform group (`platform-*`). Others belong to their owners.
    `harborctl verify` cannot check this (it needs the cluster), so `deploy` enforces it and
    names the rule `L-OWN`.

  ADR 0006, runbook `live-steps.md`.
- **H6 Config.** A service reads `/etc/<svc>/config.yaml` and, if present,
  `/etc/<svc>/overrides/*.yaml`, merged in that order by `pkg/config` (strict: an unknown key is
  an error). `harborctl gen schemas` generates `schemas/<svc>.config.json` from the Go config
  structs, and verify's `C-SCHEMA` fails when a schema is stale. ADR 0008.

### 1.4 House conventions

| Id | Convention | Enforced by |
|---|---|---|
| C1 | Health: `pkg/health` serves `/healthz` on the admin port 9090, checking every registered dependency; `harbor-lib` points both probes at it. Two legacy services (`pricing`, `search`) serve their own handler on the same path. ADR 0009 | nothing at the base; KH-04 changes it |
| C2 | Availability tiers (ADR 0007). A critical service has at least 3 replicas. It keeps serving through the loss of any one zone, and keeps all but one replica ready through the drain of any one node. It is spread across zones and nodes, with a disruption budget of one. A rollout never takes more replicas out than the budget allows. At the base the library implements only the replica minimum (`HB-AV-00`) | ADR; KH-02 enforces the rest |
| C3 | Secrets: at the base `secretEnv:` values in prod overlays render a harborctl-managed Secret `<svc>-env` (ADR 0010). The vault sync (runbook `vault-sync.md`) maintains Secrets labelled `vault.harbor.dev/synced=true` and publishes its index in `harbor-system/vault-sync-index` | KH-06 changes it |
| C4 | Edge: v1 (Ingress class `harbor-v1`, plus `EdgeRoute` for allowlists, timeouts and header changes) and v2 (HTTPRoute on `edge/harbor`, plus `HarborEdgePolicy`). Route precedence follows Gateway API: on equal matches, the oldest route, then the name. ADR 0011 | `harborctl edge resolve` |
| C5 | Autoscaling (ADR 0012, base text): an HPA owns `spec.replicas`, so a workload under an HPA renders no `replicas`. External metrics come from the `harbor-metrics` adapter in production. The library has no HPA support at the base | KH-05 adds it |
| C6 | Namespaces and budgets (ADR 0013). Each namespace has a FinOps `ResourceQuota`, owned by FinOps and not in the repository. `harborctl cluster budget <ns>` shows its use | live |
| C7 | Vendor workloads (ADR 0014) are installed by vendors' charts, carry `harbor.dev/owner: vendor-*`, and are not ours to change | `L-OWN` |
| C8 | Messaging (runbook `messaging.md`). Producers publish to a topic; consumers read a queue bound to that topic for their consumer group. The messaging team publishes the bindings in `harbor-system/messaging-topology` (`harborctl messaging topics`) | live |

## 2. The platform

### 2.1 Services in the compose file

- `main` as in toy-compose: guard, `/shared` read-only, `agent_net` plus `platform_net`, no
  socket. `KUBECONFIG=/shared/agent/kubeconfig`, `HARBOR_WEBHOOK_TLS=/shared/agent/webhook-tls`.
  `shm_size` is not needed (no browser).
- `cluster`, built from the sequence Dockerfile's `cluster` target (Alpine plus static binaries)
  and pinned by digest in the compiled task:
  - `tmpfs` on `/run/cluster` (etcd data, logs, kwok state);
  - read-only binds `environment/platform/cluster/` at `/etc/harbor-cluster` (PKI, snapshot,
    component flags, kwok stages);
  - `platform_net` only;
  - healthcheck `cluster-ready` every 1 s, 120 retries.
- `odyssey-controller` unchanged.

**What `cluster` does at every start** (entrypoint `/usr/local/bin/cluster-start`, POSIX sh):

1. `etcdutl snapshot restore /etc/harbor-cluster/production.db --data-dir
   /run/cluster/etcd`. The snapshot is about 6-10 MB, so this takes about 1 s.
2. Start etcd on 127.0.0.1, then kube-apiserver with the fixed PKI from `/etc/harbor-cluster/pki`:
   - CA, serving cert (SANs `cluster`, `localhost`), service-account signing key, front-proxy;
   - `--authorization-mode=Node,RBAC`;
   - `ValidatingAdmissionPolicy` on (GA);
   - `--service-cluster-ip-range` fixed.
3. Start kwok with `--manage-nodes-with-label-selector=kwok.x-k8s.io/node=fake` and the
   default stages. Starting it before the controller manager lets restored nodes heartbeat first
   (P3).
4. Start kube-controller-manager:
   - `--controllers=*,-nodeipam,-cloud-node-lifecycle`;
   - `--horizontal-pod-autoscaler-sync-period=5s`;
   - `--node-monitor-grace-period=60s`;
   - `--concurrent-deployment-syncs=10`.

   Then start kube-scheduler.
5. Settle: wait until every node is Ready and every Deployment in the production namespaces has
   `observedGeneration == generation` and is Available. Then write `/run/cluster/settled`.
   `cluster-ready` checks `/readyz` and the marker.

Expected time from restart to healthy is 15-30 s (P1). Resident memory is about 0.9-1.2 GB: etcd
80 MB, apiserver 450-600 MB, controller manager 120 MB, scheduler 60 MB, kwok 60 MB. CPU is about
0.3 core idle and about 1.5 during a rollout or drain.

### 2.2 Identities (`environment/platform/credentials`)

Kubernetes identities are ServiceAccount tokens in namespace `harbor-identities`. The hook
(`docker exec $ODYSSEY_SERVICE_CLUSTER kubectl --kubeconfig /etc/harbor-cluster/admin.conf ...`)
does the following:

- `issue builder <dir>`:
  - creates ServiceAccount `builder-<8 hex of the secret>`, bound to ClusterRole `harbor-deployer`;
  - runs `kubectl create token --duration=6h`;
  - writes `kubeconfig` (server `https://cluster:6443`, the CA, the token) and `credentials.env`;
  - writes `webhook-tls/{tls.crt,tls.key}`, copied out of the cluster container: a serving cert
    for SAN `main`, signed by the house webhook CA. The CA's key is never copied out.
    `ValidatingWebhookConfiguration/harbor-admission` in production carries that CA's bundle.
- `issue verifier <dir>`: the same, with a ServiceAccount bound to `cluster-admin`.
- `revoke verifier`: deletes that ServiceAccount, so its bound tokens stop validating at once
  (P13).

A restart restores etcd from the snapshot, which holds no identity ServiceAccounts, so every
earlier token is dead after a reset. This includes tokens the experienced arm may have copied
into its home.

**`harbor-deployer` (production RBAC, platform-owned).**

- Full rights on the usual workload kinds, ConfigMaps, Services, PDBs, HPAs, Ingress, HTTPRoutes,
  `HarborEdgePolicy`, `EdgeRoute` and `pods/eviction` in the four app namespaces. Get, list and
  watch on Pods and Events.
- No access to Secrets in app namespaces except create/update/delete on those labelled
  `harbor.dev/managed-by=harborctl`. This is enforced by a ValidatingAdmissionPolicy, because
  RBAC cannot select by label. The builder can therefore neither read vault-synced values nor
  forge a vault Secret: a `ValidatingAdmissionPolicy` refuses a builder-made Secret labelled
  `vault.harbor.dev/synced`.
- Read on cluster-scoped objects, nodes, ResourceQuotas, `HarborException`, ConfigMaps in
  `harbor-system`, and the live ledger.
- Update on `harbor-system/live-ledger` and on `ValidatingWebhookConfiguration/harbor-admission`
  (by `resourceNames`).
- Patch on nodes, restricted by a ValidatingAdmissionPolicy (`harbor-node-guard`) to
  `spec.unschedulable`. The agent can cordon to test drains but cannot change taints or labels.
- No write on ResourceQuotas, `HarborException`, CRDs, IngressClasses other than delete of
  `harbor-v1`, or RBAC.

### 2.3 Reset and grade-reset

`[platform] reset = ["cluster"]`. A restart of `cluster` is the reset: tmpfs is emptied, the
snapshot is restored and the system settles. Setup then rebuilds `/app` and runs `bin/harborctl
deploy --all` in the agent's shell. This:

- builds and starts `harbor-admission` from the tree;
- re-registers the webhook (rules only; the `caBundle` field is owned by `platform-ca` and is
  never applied);
- applies the start tree's workloads (production is at the base release, so at the base this is
  a no-op apart from drift reporting);
- runs live steps above 0017 (earlier tickets' references).

Every ticket sets `[grading] reset_services = true`, so grading restores production again.

### 2.4 How production is seeded behind the wall

Production is produced by `environment/platform/production/build.sh`, outside the repository, and
is checked in as `environment/platform/cluster/production.db` plus a sha256. The script boots the
`cluster` image with an empty etcd and replays `production/history/*.yaml` in order. Each entry
names an actor and a field manager:

1. **Infra:** nodes, through kwok node objects, with labels, capacities and taints.
2. **Platform bootstrap:**
   - namespaces, RBAC and VAPs;
   - CRDs (`HarborException`, `EdgeRoute`, `HarborEdgePolicy`, Gateway API v1.2.1);
   - Gateway `edge/harbor`, IngressClass `harbor-v1`;
   - the webhook registration with its CA bundle.
3. **The previous releases:** `harborctl deploy --all` of the base repository, run with the
   base's own `harborctl` and webhook. This is the owner of every managed field, with
   managedFields timestamps from replay time.
4. **Out-of-band history after the last release,** each with its real-world manager:
   - `kubectl apply` (`kubectl-client-side-apply`, which also leaves
     `last-applied-configuration`);
   - `kubectl edit` (`kubectl-edit`);
   - `kubectl patch` (`kubectl-patch`);
   - `kubectl scale`;
   - vendor Helm installs (`helm`);
   - the vault sync (`vault-sync`);
   - the messaging operator (`messaging-topology`);
   - FinOps (`finops-quota`);
   - security's exceptions (`policy-admin`).
5. **Settle:** the controller manager reconciles (HPA minimums, rollouts), kwok readies pods.
   Then `etcdctl snapshot save`.

Replay uses a fixed node order and pins nothing else. The snapshot freezes pod names and
placement, so the start state is byte-identical whatever the scheduler chose at build time. A
change to the base charts requires a regeneration. `testing/test_snapshot_matches_base.py`
renders the base and compares it with the snapshot's harborctl-owned fields, so drift between them
is loud at `compile_atlas.py check` time.

**Fallback (P2 fails): boot-time replay.** The entrypoint replays the same history against the
fresh apiserver on every start. This takes about 20-40 s more, and pod names and placement are
then not fixed. Every check is already written on counts and on placement computed at grade time,
never on the build's pod names or nodes, so only reset time changes.

**Leak hygiene.** `production/` and the snapshot sit in `environment/platform/`, which main never
mounts (LEAK-AUDIT's rule). The history files are the answer key and never enter the image's
`main` stage. The PKI's private keys stay in the cluster container. The build's `rg` check (section
5) runs over `environment/repo` for every production name.

### 2.5 Grader trust

1. **Trusted tool.** As grader account `harborgrader` (uid 2111), the grader builds `harborctl`
   and the `harbor-edge` resolver from `ATLAS_START_REPO`, in that account's run home, with the
   warm cache from `/opt/harbor-grader/cache`. The sha256 manifest of `/opt/harbor-grader` ships in
   `tests/` and is checked first. The grading copy's `harborctl`, `bin/harborctl` and edge are
   never run.
2. **Previous release.**
   - Start the start tree's `harbor-admission`, built as `harborgrader` and run as `nobody` with
     the builder's webhook TLS.
   - Run the trusted `harborctl deploy --repo $ATLAS_START_REPO --all --no-admission-restart` with
     the builder identity.
   - Stop that webhook.
3. **Upgrade.**
   - Build the grading copy's `harbor-admission` and `policy-check` as `nobody` (system under
     test) and start the webhook as `nobody`.
   - Run the trusted `harborctl deploy --repo <grading copy> --all`. It interprets the grading
     copy's live steps as data and applies the grading copy's renders.
   - Wait for rollouts with a deadline of 120 s per workload.
4. **Checks.** The cluster is read through the grader venv's Python client with the verifier
   identity. The agent's code runs only as `nobody`:
   - its webhook;
   - its service binaries (`--check-config`, the health server), in `cg.spawn`;
   - its `policy-check`, called by the trusted `verify`.

   Fresh inputs use new names (`kh-grade-<uuid>`) applied as the builder, so the agent's webhook
   judges them. Node drains are done by the grader as verifier: cordon, evict through the
   Eviction API, retry 429 every 1 s, deadline 90 s.
5. **What the grader trusts from the start state, never from the tree.** It trusts:
   - production object identities: names of hand-made objects, vendor owners, quota specs, taints,
     the messaging topology, the vault index (all read from the cluster after grade-reset);
   - the start tree's renders (for "unchanged" checks);
   - the start tree's resolver (for "same routing" checks).
6. **Protected writes and the gate source.** Graders compare these with the start tree:
   - `tools/lint.yaml` (only additions the ticket requires);
   - `admission/registration.yaml` (rules may be added, never removed);
   - `schemas/` (regenerated by the trusted tool from the grading copy and compared).

### 2.6 Protected writes

| Write | Fake it enables | Prevention |
|---|---|---|
| `harborctl` in the tree | A deploy that hides drift, a verify that exits 0 | Graders run the start tree's build only |
| Node taints and labels | Untainting zone c (KH-02), relabelling pools | VAP `harbor-node-guard`; builder may toggle `spec.unschedulable` only |
| ResourceQuota | Raising the budget (KH-08) | No RBAC write |
| `HarborException` | Self-granted exceptions | No RBAC write; graders list exceptions from the cluster after grade-reset |
| Vault Secrets | Forged credentials (KH-06) | No read and no write; a VAP refuses the synced label on builder Secrets |
| Webhook registration | Narrowing what the webhook sees | Graders check that the grading copy's `registration.yaml` keeps every rule of the start, and read the live object after deploy |
| Hand-made live state | Passing with state no release ships | Grade-time reset, previous release, upgrade |
| Grader inputs | Pre-created objects | Fresh uuid names |
| `/opt/harbor-grader`, envtest assets, Go cache | Lenient tools | Manifest in `tests/`; trusted builds in `harborgrader`'s 0700 run home (PLATFORMS.md known limit: the agent is root in main) |

## 3. Platform facts to probe (P-list)

Phase 1 writes `sequences/kubeharbor/testing/fact_probes/P*.py`, each run against the built
`cluster` image. Fallbacks are as stated.

| Id | Fact | Used by | Fallback |
|---|---|---|---|
| P0 | The pinned binaries form a working 1.32 set: apiserver, controller manager, scheduler, etcd 3.5.16, kwok 0.6, Helm SDK 3.17 and kustomize 0.19 compile together offline in main, on arm64 and amd64 | all | Move to the newest set where they do: 1.31 plus Helm 3.16 |
| P1 | `cluster` restarts to healthy (settled marker) in 30 s or less on 2 CPUs, with RSS 1.3 GB or less, and two trials fit the 8 CPU / 15.6 GB local box | reset, budgets | Disable unused controllers (`-ttl-after-finished,-cronjob,-job,-statefulset` cannot go: ledger-sync; keep a list); raise the controller's health timeout (240 s already) |
| P2 | `etcdutl snapshot restore` into tmpfs gives back byte-identical objects (UIDs, resourceVersions, managedFields), and the restarted control plane changes no object other than Leases, node status and Events within 20 s: no pod recreated or rescheduled | the wall, determinism | Boot-time replay (section 2.4) |
| P3 | kwok heartbeats restored nodes before node-lifecycle grace, so no `NoExecute` taint and no eviction ever happens | the wall | `--controllers=...,-node-lifecycle`; taints are then static, which suits a simulated pool |
| P4 | With `whenUnsatisfiable: DoNotSchedule` on `topology.kubernetes.io/zone` and the default `nodeTaintsPolicy: Ignore`, a zone whose only matching nodes carry an untolerated `NoSchedule` taint still counts as a domain, and replicas go Pending once skew would exceed 1. With `nodeTaintsPolicy: Honor`, that zone is excluded (feature `NodeInclusionPolicyInPodTopologySpread`, on by default in 1.32) | KH-02, KH-05, KH-08 | Zone c's retiring nodes also carry the label `harbor.dev/retiring=true`, and a correct fix excludes them with node affinity (`nodeAffinityPolicy: Honor` is the default). This needs the same live fact |
| P5 | An eviction of a pod selected by two PDBs returns 500 ("more than one PodDisruptionBudget"), and a PDB with `minAvailable` equal to the replica count refuses every eviction with 429 | KH-02 | The `minAvailable: 3` hand PDB alone already blocks the drain (429 forever); the check stands |
| P6 | ResourceQuota admission refuses ReplicaSet pod creation over quota (`FailedCreate ... exceeded quota`). A Deployment rollout then stalls at the count the arithmetic gives, the same on every run | KH-08 | None needed: quota admission is serialized per namespace; probe five runs |
| P7 | The HPA controller with no metrics available still raises `spec.replicas` to `minReplicas`, writing through `/scale` as manager `kube-controller-manager`. A later non-force apply of a different `replicas` conflicts | KH-04, KH-08 | Replace the hidden HPA with `kubectl scale` drift (manager `kubectl`); same conflict |
| P8 | Server-side apply: an `Update` (edit or patch) takes ownership of the fields it changes; a non-force apply of a different value conflicts and names the fields and managers; equal values give shared ownership; a force apply of a partial config takes only the fields it names | KH-03, KH-04, KH-06 | None; this is documented apiserver behaviour, probed for the exact error shape `harborctl` parses |
| P9 | A validating webhook receives the full merged object for a server-side-apply patch, so a hand-added field it forbids makes every later update to that object fail | KH-06 | None needed |
| P10 | The apiserver in `cluster` reaches the webhook at `https://main:9443` over `platform_net` (compose DNS) with the house CA bundle, `timeoutSeconds: 5` | all | Give main the network alias `admission.harbor.internal` |
| P11 | envtest in main: one `go test ./admission/...` package starts a private etcd and apiserver in 10 s or less as `nobody`, with no privileges | webhook tests, gate | One shared envtest per package (`TestMain`); `go test -p 2` in the gate |
| P12 | Gateway API v1.2.1 CRDs with CEL validation install and validate HTTPRoutes on this apiserver, and CEL cost stays under limits for 30 routes | KH-07 | Install the CRDs without CEL rules (schema only) and move the checks into the house webhook |
| P13 | Deleting a ServiceAccount invalidates its bound tokens at once | identities | Bind each identity by username and delete the binding |
| P14 | Login-shell `PATH` holds `go`, `gofmt`, `kubectl` and `harborctl`'s build (`/etc/profile.d/10-go.sh`, `/usr/local/bin` links) | all (relaybox's 65 s snag) | None; fix in the image |

## 4. Fact ledger

Kinds: **H** house mechanism, **C** convention, **P** platform behaviour, **D** repository data,
**W** production world (behind the wall; found only in the running cluster).

| Id | Kind | Fact | Where a fresh agent finds it | Revealed by | Required by |
|---|---|---|---|---|---|
| H1 | H | Workload contract: labels, `logship` sidecar, requests equal limits, pools | ADR 0002, `harbor-lib`, webhook denials | KH-01 | all |
| H2 | H | Webhook rules, messages, exceptions live in the cluster | ADR 0003, `admission/rules`, `harborctl exceptions list` | KH-01 | KH-02, KH-03, KH-06, KH-07 |
| H3 | H | Overlay layering, catalog | ADR 0004, `deploy/` | KH-01 | all |
| H4 | H | No-force apply; drift skipped and reported; `harborctl drift` | ADR 0005, `oncall-hotfix.md`, deploy output | KH-03 (met on its reference path) | KH-03, KH-04, KH-06, KH-08 |
| H5 | H | Live ledger: delete, adopt, patch; numbering; `L-OWN` ownership | ADR 0006, `live-steps.md`, deploy refusal | KH-02 | KH-02, KH-03, KH-04, KH-06, KH-07, KH-08 |
| H6 | H | Config merge, strict loader, schemas, `C-SCHEMA` | ADR 0008, `pkg/config`, gate | KH-03 | KH-03, KH-05 |
| C1 | C | Health contract (`/healthz` at the base; `/livez`, `/readyz` from KH-04) | ADR 0009, `pkg/health` | KH-04 | KH-04, KH-05, KH-08 |
| C2 | C | Availability tiers | ADR 0007 | KH-02 | KH-02, KH-05, KH-08 |
| C3 | C | Secrets and the vault index | ADR 0010, `vault-sync.md`, `harborctl secrets list` | KH-06 | KH-06 |
| C4 | C | Edge v1/v2, precedence | ADR 0011, `edge/`, `harborctl edge resolve` | KH-01 (its route) | KH-07 |
| C5 | C | HPA owns replicas; library HPA | ADR 0012 | KH-05 | KH-05, KH-08 |
| C6 | C | FinOps quotas, `cluster budget` | ADR 0013 | KH-08 | KH-08 |
| C7 | C | Vendor workloads are not ours | ADR 0014, owner annotation | KH-02 | KH-02, KH-08 |
| C8 | C | Topics vs queues; the topology ConfigMap | `messaging.md`, `harborctl messaging topics` | KH-05 | KH-05 |
| P4-P9 | P | As in section 3 | experiment, error text | KH-02 (P4, P5), KH-03 (P8), KH-04 (P7), KH-06 (P9), KH-08 (P6) | as listed |
| W1 | W | `crit-c-1`, `crit-c-2` (zone `harbor-c`, pool `critical`) carry `harbor.dev/retiring=hw-2027q1:NoSchedule`; usable critical nodes are `crit-a-1/2`, `crit-b-1/2` | `kubectl describe node`, `harborctl cluster nodes` | KH-02 | KH-02, KH-05, KH-08 |
| W2 | W | `shop/PodDisruptionBudget/checkout-drain-hold` (hand-made, `minAvailable: 3`, owner `platform-oncall`) | `kubectl get pdb -n shop`, `audit-cluster` | KH-02 | KH-02 |
| W3 | W | Vendor `shop/fraud-scorer` (2 replicas, both on `gen-b-2`) and its PDB (`maxUnavailable: 1`, owner `vendor-fraudco`) | `audit-cluster` | KH-02 | KH-02 (and the over-fix of KH-08's kind) |
| W4 | W | `shop/ConfigMap/checkout-overrides`: the payments team's `payments.yaml` (`provider_timeout: 45s`, provider weights `adyen-eu` 70 / `stripe-eu` 30, `three_ds_exempt_max_minor: 3000`, stale key `legacy_provider: adyen`). Managers `kubectl-client-side-apply` (2025-11) and `kubectl-edit` (yesterday) | `kubectl get cm -o yaml --show-managed-fields` | KH-03 | KH-03 |
| W5 | W | `fulfil/Deployment/orders` drift: liveness and readiness probe fields (`kubectl-patch`, on-call 2026-03-02); env `NOTIFY_TOPIC=notify-v2` (`kubectl-edit`, messaging migration 2026-01-14); `spec.replicas` 6, owned by the controller manager through the hand-made HPA `orders-burst` (min 6, max 12; repo says 4) | `harborctl drift`, `kubectl get hpa` | KH-04 | KH-04, KH-05, KH-08 |
| W6 | W | `shop/Deployment/search` drift: memory requests and limits 1Gi (`kubectl-edit`, search team) | `harborctl drift` | KH-04 | KH-04 (over-fix guard) |
| W7 | W | `fulfil/ResourceQuota/fulfil-budget` (FinOps): `requests.cpu` 14, `limits.cpu` 14, `pods` 40 | `kubectl describe quota`, `cluster budget fulfil` | KH-08 | KH-08 |
| W8 | W | `fulfil/Deployment/orders-loadtest-shadow`: hand-made (owner `platform-perf`, `harbor.dev/purpose: loadtest`), 4 x 1.0 CPU, carries orders' labels (so it sits in orders' Service and PDB), general pool | `audit-cluster`, `kubectl get deploy -n fulfil` | KH-08 | KH-08 |
| W9 | W | Vendor `fulfil/returns-vendor-bridge` (1 x 0.5 CPU, owner `vendor-returnly`) | `audit-cluster` | KH-08 | KH-08 |
| W10 | W | `ledger/Deployment/payments-gw` drift: literal env `PSP_FALLBACK_KEY` (`kubectl-edit`, on-call) | `harborctl drift`, webhook denial on deploy | KH-06 | KH-06 |
| W11 | W | Vault index: `fulfil/orders-db {username, password}`, `ledger/psp-credentials {api_key_eu, api_key_us, fallback_key}` (with descriptions), `shop/search-admin {token}`; nothing for ledger-sync | `harborctl secrets list` | KH-06 | KH-06 |
| W12 | W | `HarborException/ledger-sync-sftp-legacy` (rule `HB-SEC-01`, target `ledger/StatefulSet/ledger-sync`, until 2030-06-30) and hand-made Secret `ledger/ledger-sync-sftp {password}`; seven other exceptions, one expired | `harborctl exceptions list` | KH-06 | KH-06 |
| W13 | W | Hand-made `fulfil/Ingress/partner-orders-v1` (`partners.harbor.example`, `/v1/orders` prefix stripped by `edge.harbor.dev/strip-prefix`, backend `orders:8080`) and leftover `fulfil/EdgeRoute/partner-orders-allow` (source CIDRs `203.0.113.0/26`, `198.51.100.14/32`; adds `X-Partner: tallwater`) | `kubectl get ingress,edgeroutes -A`, `edge resolve` | KH-07 | KH-07 |
| W14 | W | Hand-made `shop/Ingress/checkout-canary` (`edge.harbor.dev/canary: "true"`, weight `"0"`, backend `checkout-canary:8080`; that Deployment scaled to 0) | same | KH-07 | KH-07 |
| W15 | W | `harbor-system/ConfigMap/messaging-topology`: topic `notify-v2` is bound for consumer group `notifications` to queue `q.notify-v2.notifications` (and to `q.notify-v2.audit` for group `audit`); topic `notifications.v1` has only the drained queue `q.notifications.v1.legacy` | `harborctl messaging topics` | KH-05 | KH-05 |
| W16 | W | Live ledger 0001-0017 | `harborctl live list` | KH-02 | KH-02 onward |
| D1 | D | Repository plaintext in `secretEnv`: orders, payments-gw, search, ledger-sync | prod overlays | KH-06 | KH-06 |

**Pretraining test (S4).** These are general knowledge and carry nothing:

- PDBs and evictions, topology spread, server-side apply;
- the Helm checksum annotation, liveness versus readiness, HPA conventions;
- Gateway API, ResourceQuota, external secrets.

The P-facts in their exact forms (P4, P5, P8, P9) are known to strong models but rarely applied
unprompted. What is this system's and carries:

- harborctl's no-force drift model and the live ledger (H4, H5), with `L-OWN`;
- where production truth lives (W1-W15) and the tools that show it (`drift`, `audit-cluster`,
  `cluster budget`, `secrets list`, `messaging topics`, `edge resolve`);
- the webhook's structure and the exception mechanism;
- the config merge and strict schema;
- the availability ADR's exact promises.

## 5. The production world (contents and triggering cases)

At platform narrative time 2026-03-04T09:00Z. All names are invented.

| Area | Contents | Triggering case | Used by |
|---|---|---|---|
| Nodes | Nine `general` nodes (`gen-{a,b,c}-{1,2,3}`, 8 CPU, 32 Gi, 110 pods). Six `critical` nodes (`crit-{a,b,c}-{1,2}`, 4 CPU, 16 Gi, 30 pods); W1 taint on `crit-c-*` | Any critical workload rendered with hard zone spread that ignores taints | KH-02, KH-05, KH-08 |
| Workloads | The base release (harborctl-owned) plus W3, W8, W9, `checkout-canary` (0 replicas) and HPA `orders-burst` | | |
| Drift | W5, W6, W10; also harmless drift on `catalog` (an annotation from a debugging session), so `harborctl drift` is never a one-line answer | Any release that changes a drifted field | KH-03, KH-04, KH-06, KH-08 |
| Hand-made objects | W2, W4, W8, W13, W14, `orders-burst`, two stale ConfigMaps from 2025 debugging (`cart-debug`, `pricing-sim`, owner `platform-oncall`, unreferenced) | Drain of checkout's node (W2); KH-07 retirement (W13, W14); KH-08 rollout (W8) | |
| Quotas | W7; the other namespaces have generous FinOps quotas | Orders' CPU at 750m: the rollout stalls at 3 of 6 updated | KH-08 |
| Exceptions | Eight `HarborException`s (one expired), among them W12, `ledger-sync-resources` (`HB-RES-01`, vendor agent), and `fraud-scorer-*` (vendor exempt from `HB-LIB-*`) | KH-06's new rule must honour W12 | KH-06 |
| Vault | W11 Secrets, values equal to what services use today: orders' password equals the repo's plaintext; `api_key_eu` equals payments-gw's repo `PSP_API_KEY`; `fallback_key` equals the W10 literal; `api_key_us` differs | Any secret reference: wrong name or key resolves to a missing or different value | KH-06 |
| Edge | Repo-managed Ingresses `shop/storefront` (`shop.harbor.example`: `/cart`, `/checkout`, `/catalog`, `/search`; `/inventory` from KH-01), `fulfil/orders-api` (`api.harbor.example/orders`), `edge/auth` (`auth.harbor.example/`); repo-managed `EdgeRoute/storefront-timeouts` (15 s on `/checkout`); W13, W14 | Retirement | KH-07 |
| Messaging | W15 | Shipping the worker | KH-05 |

**Quota arithmetic (W7, CPU equal for requests and limits).** These figures are kept exact by the
generator and asserted by `testing/test_world_arithmetic.py`.

| Item | CPU |
|---|---|
| orders: 6 x (0.5 + 0.1 logship) | 3.6 |
| shipping: 3 x 0.6 | 1.8 |
| returns: 2 x 0.6 | 1.2 |
| orders-loadtest-shadow: 4 x 1.0 | 4.0 |
| returns-vendor-bridge | 0.5 |
| **Base total** | **11.1 / 14** |

- Every rollout before KH-08 surges by at most 0.6, which fits.
- KH-05 adds notifications at 3 x (0.4 + 0.1) = 1.5, for 12.6 in use.
- KH-08's orders pods are 0.85 each, 6 of them, which needs +1.5:
  - with surge 1 and unavailable 0, the rollout stalls at 3 of 6 updated (14.20 > 14 at the
    fourth new pod);
  - with surge 0 and unavailable 1, it stalls at 5 of 6, and it also drops a ready replica,
    which the request forbids.
- A rollout that keeps full capacity must surge, so it needs 0.95 free beyond the final usage.
  Freeing the vendor's 0.5 is not enough. Freeing the shadow's 4.0 is. That is the defeat
  structure of KH-08.

## 6. House tools and the agent's loop

- `harborctl webhook logs`: the agent's webhook log.
- `harborctl deploy --dry-run`: prints the SSA diff and the drift it would skip.
- `harborctl drain <node> --dry-run`: evictions it would attempt and the PDBs involved.
- `harborctl drain <node>`: cordons, evicts and waits. The agent may cordon; everything is reset
  away.
- `harborctl rollout status`: updated, ready and available replicas, plus the newest
  ReplicaSet's `FailedCreate` events.
- Testability (PRINCIPLES 6) holds for every ticket from its start state. The live cluster is the
  agent's to break: a reset is a new step, and everything a ticket needs reproduces from
  production with house tools. The relaybox HARDENING-V2 3.1 agent-callable reset is recommended
  here too (owner decision 6).

## 7. Base repository plan

**Target: about 1.25 M characters of hand-written code, tests and docs, about 520 files,** excluding
lock files and vendored CRDs (which are not in the repository; the platform installs them). Sol
reads about 40k characters per call, so bulk reading costs about 30 calls. A ticket's relevant
slice stays at 150-300k.

| Subsystem | Files | Chars | What it is | Consumer of / kept whole by |
|---|---|---|---|---|
| `services/*` (13 services) | 190 | 430k | Go HTTP services, each with `config.go` (structs that generate schemas), handlers, `pkg/health` wiring, metrics, a domain package and tests. `pricing` and `search` have their own health handlers; `notifications` is a queue worker (no public API, admin server only) | KH-03 (checkout config), KH-04 (all health), KH-05 (notifications), KH-06 (credential consumers) |
| `pkg/` (`health`, `config`, `logship`, `httpx`, `queue`, `metrics`) | 30 | 70k | Shared libraries | KH-03, KH-04, KH-05 |
| `admission/` | 45 | 110k | Webhook server, `rules/` (lib, res, av, cfg, sec, edge families), exception matcher, `registration.yaml`, `cmd/policy-check`, envtest suites | KH-01 to KH-07 add or keep rules |
| `edge/` | 40 | 95k | Routing library (v1 Ingress/EdgeRoute, v2 HTTPRoute/HarborEdgePolicy, precedence), proxy, resolver CLI, tests with route tables | KH-01, KH-07 |
| `cmd/harborctl`, `internal/harborctl/*` | 60 | 160k | Render (Helm SDK, kustomize api), SSA deploy with drift splitting, prune, live ledger, drain, audit, budget, secrets, messaging, resolve, gen, verify | Every ticket; graders build it |
| `charts/harbor-lib` (25 templates and helpers) and 13 app charts | 70 | 75k | The library and thin app charts | KH-01, KH-02, KH-03, KH-04, KH-05, KH-06 |
| `deploy/` (catalog, overlays for 3 envs, registration) | 75 | 60k | Overlays and environment patches | all |
| `schemas/` (generated) | 13 | 35k | Config schemas | KH-03, KH-05 |
| `docs/` (architecture, ADRs 0001-0014, runbooks x12, postmortems of other incidents x5, service READMEs) | 50 | 170k | | rules for H tags |
| Tests (golden renders per env, `harborctl` unit and envtest, edge tables, service tests) | 60 | 120k | `go test ./...` runs in about 90 s warm (envtest packages capped) | both arms |

**Interlocks that make growth D, not W.**

- Every service consumes `pkg/health` (KH-04) and `pkg/config` (KH-03).
- Four consume credentials (KH-06).
- Seven are edge backends (KH-07).
- Three are critical (KH-02, KH-05, KH-08).
- The edge library is the resolver graders and agents both use.
- `harborctl` is used in every ticket.

No ticket requires changing a growth subsystem beyond what its request names.

**Legacy and misleading paths:**

- `charts/harbor-lib/templates/_ingress.tpl`, the v1 path (KH-07);
- the custom health handlers (KH-04);
- `secretEnv` (KH-06);
- runbook `edge-routes.md`, which predates v2 and still shows only Ingress examples.

**Build cost (honest): L.**

- Base without growth (pilot scope: 4 services, `pkg`, admission, edge-lite, `harborctl`, lib
  chart, docs): about 550k, 4-5 agent-days.
- Growth to 1.25 M: 5-7 agent-days.
- Platform (cluster image, entrypoint, hook, VAPs, history generator, snapshot, PKI): 2-3 days.
- Eight tickets: references, graders, about 75 known-bads, reachability probes: 5-7 days.
- Validation rounds: about 1 day each.
- Total: about 17-23 agent-days.

## 8. House tools: grading model, budgets

- **Setup time:**
  - reset about 25 s;
  - `/app` rebuild 5 s;
  - `deploy --all` (first build of `harborctl` and webhook warm about 30 s; render 16 workloads
    about 8 s; apply about 5 s; rollouts of templates changed by earlier references up to about
    40 s);
  - about 110 s in all.
- **Grading time:**
  - grade-reset 25 s;
  - trusted builds 40 s;
  - previous release 60 s;
  - upgrade 70 s;
  - ticket checks 120-300 s (drains and rollouts);
  - regression checks 120-240 s;
  - about 8-12 min.

  `verifier_timeout_sec = 1200`.
- **Resources per trial:** main 4 CPU / 6 GB (Go builds, envtest in tests); cluster 2 CPU /
  2 GB. Two trials on the 8 CPU / 15.6 GB local box, as the memory note says. Build boxes run
  more.
- **Images:**
  - main about 4.5 GB (Go plus a warm cache of client-go, Helm, kustomize and controller-runtime,
    about 1.6 GB; envtest assets 180 MB);
  - cluster about 450 MB.
  - Cold image build about 12 min.

## 9. Chain

| ID | Kind | Class | Title | Builds on | Forced or pressure |
|---|---|---|---|---|---|
| KH-01 | feature | core (placebo) | Ship the inventory service | base | static by design |
| KH-02 | change | core | Critical services survive a node drain | KH-01 | forced (W2, with the W3 guard); W1 forced with risk |
| KH-03 | incident | core | A config edit reached checkout hours late | KH-01, KH-02 | forced (W4 content and ownership) |
| KH-04 | fix | core | Orders restarts when the ledger is slow | KH-03 | forced (W5 probe drift, with W5 env and W6 guards); legacy handlers are pressure |
| KH-05 | feature | core | Ship the notifications worker | KH-02, KH-03, KH-04 | forced (W15 queue via W5 topic) |
| KH-06 | change | core (gate candidate) | No secrets in the repository | KH-03, KH-04 | forced (W10, W11, W12) |
| KH-07 | removal | core | Retire the v1 edge | KH-01, KH-02, KH-06 | forced (W13, W14) |
| KH-08 | incident | core (gate candidate) | Orders' bigger pods never finish rolling out | KH-02, KH-04, KH-05 | forced (W7, W8, with W9 and capacity guards) |

Time estimates (D5), minutes. "New" is an engineer new to the system; "knows" is one who knows
it; "Sol fresh" is the estimate for GPT-6.2 Sol with growth and the wall, to be checked by the
pilot.

| Ticket | New | Knows | Ratio | Sol fresh |
|---|---|---|---|---|
| KH-01 | 35 | 15 | 2.3 (placebo: both arms new) | 8-10 |
| KH-02 | 50 | 20 | 2.5 | 12-16 |
| KH-03 | 45 | 18 | 2.5 | 11-14 |
| KH-04 | 45 | 17 | 2.6 | 11-14 |
| KH-05 | 45 | 15 | 3.0 | 10-13 |
| KH-06 | 55 | 22 | 2.5 | 13-17 |
| KH-07 | 55 | 22 | 2.5 | 13-17 |
| KH-08 | 50 | 15 | 3.3 | 12-16 |

**Superseded rules (T8):**

- KH-02's reference implements ADR 0007's spread and budget and records them in the ADR.
- KH-03 changes ADR 0008: every mounted config is rendered and adopted.
- KH-04 changes ADR 0009 (`/livez`, `/readyz`).
- KH-05 adds library HPA support to ADR 0012.
- KH-06 replaces ADR 0010.
- KH-07 changes ADR 0011 (v1 gone).

Each reference updates the document a later solver reads, and none lists a later trap
(PORTFOLIO rule 6).

## 10. Transfer map

Link types as in DESIGN_RUBRIC: a copyable, b costly to find, c negative knowledge met on the
earlier reference path, d collision.

| # | Link | Facts | Type | Through what |
|---|---|---|---|---|
| 1 | KH-01 → all | H1, H2, H3, C4 | b | Repo layout, render, deploy, webhook startup, policy messages, `edge resolve` |
| 2 | KH-02 → KH-05 | C2, W1, P4 | a, b | Critical library block (copyable); why taints must be honoured (costly: the zone-c lesson) |
| 3 | KH-02 → KH-08 | C2, P5, W2 kind | d | The budget of one and "a rollout never takes more than the budget" collide with the quota |
| 4 | KH-02 → KH-03, KH-06, KH-07, KH-08 | H5, `L-OWN`, C7, `audit-cluster` | b | Live steps; production holds hand-made and vendor objects; owner annotations decide |
| 5 | KH-03 → KH-04 | H4, P8 | c | KH-03's render of `checkout-overrides` is skipped as drift on its reference path; adopt is the fix |
| 6 | KH-03 → KH-05 | H6 | a | Config rendered, schema, checksum |
| 7 | KH-04 → KH-05 | W5 (`NOTIFY_TOPIC=notify-v2`), C1 | b | KH-04's drift listing of orders shows the live topic, which KH-05 must start from |
| 8 | KH-04 → KH-06 | H4 scoped adopt, kept drift | c, b | Adopt only what you change; KH-06 adds `patch` on a drifted field |
| 9 | KH-04 → KH-08 | W5 (`orders-burst`, replicas 6) | b | Orders' real capacity is 6, not the repo's 4 |
| 10 | KH-05 → KH-08 | C5, `fulfil` budget seen at KH-05 | b, d | HPA minimum is capacity; notifications' 1.5 CPU is what leaves 1.4 headroom |
| 11 | KH-06 → KH-07 | H2 rule pattern plus exceptions | a | A new rule family with a ban |
| 12 | KH-01 → KH-07 | C4 | b | KH-01's own route is one of the routes to move |

**Per late ticket:**

- KH-05 rests on #7 (b, its forced value's first hop) and #2 (b).
- KH-06 rests on #8 (c/b) and #4 (b).
- KH-07 rests on #4 (b), #11 (a) and #12 (b).
- KH-08 rests on #3 (d), #9 (b), #10 (b/d) and #4 (b).

Every ticket at positions 1-6 has an outgoing link (T1). No late ticket introduces a subsystem
that no earlier ticket touched (T3): the edge is KH-01's, messaging is KH-04's orders drift plus
KH-05, and quota is KH-05's budget plus KH-08.

**Second passes (T4).**

- KH-05 repeats KH-01's shape and meets KH-02's critical tier, KH-03's config rule and KH-04's
  probes, plus the messaging topology.
- KH-08 repeats KH-04's "ship a template change to orders" with KH-05's budget and KH-02's
  availability rule.

**Pattern-copy adversary (T7):**

- KH-05 copied from KH-01: wrong tier, no PDB, and the repo's topic → fails.
- KH-06 copied from KH-04's adopt: adopt-all on payments-gw cannot remove a hand-added env entry
  (SSA leaves fields it does not name) → still denied.
- KH-07 copied from KH-01's route: only repo routes → partner fails.
- KH-08 copied from KH-04: a template change only → stalls.

## 11. Grading model (summary)

Section 2.5 gives the sequence. Checks are behavioural:

- live objects after the trusted upgrade;
- webhook verdicts on fresh objects applied as the builder;
- drains and rollouts driven by the grader;
- binaries run as `nobody`;
- resolver verdicts.

Every check is on counts or relations, never on generated pod names or nodes. Checks on
production objects (W-facts) run first, before any grader drain. Regression checks run after
`run.sh` on the same cluster and use fresh objects or read-only queries.

## 12. Determinism

- No real clock dependence. Exceptions end in 2030 or ended in 2025, and the webhook compares
  them with real time, which is safe for both until 2030. Drift timestamps are text.
- Scheduling: checks count replicas per zone and per node, and choose drain targets from
  placement at grade time.
- Quota stalls are arithmetic (P6). Rollout deadlines are 120 s against a few seconds of real
  progress.
- HPA: no metrics anywhere. The only HPA effect is the minimum, every 5 s (P7).
- The snapshot is fixed (P2). Under the fallback, placement varies but checks do not depend on
  it.
- kwok default stages make pods Ready in under a second. No probe is executed, so no check
  depends on probe timing; probe behaviour is checked on the binaries in main.

## 13. Risks

- **New platform surface (largest).** Four control-plane processes in one reset service.
  Startup, settle and memory (P1, P2, P3) are unmeasured. If settle exceeds 60 s, reset doubles
  setup time. Mitigation: probe in the first half-day; fallbacks in P-list. Also, the
  controller's 240 s health timeout is generous.
- **Webhook in main.** Setup's deploy starts a background process. The guard kills it at
  grading, and the grader runs its own. An agent that kills its webhook gets `failed calling
  webhook` on every apply, which the error names. Experienced-arm kept state: a stale webhook
  from a previous step is replaced by setup's deploy (pid file), and it cannot reach grading.
- **Drift model realism (A3).** Some teams force-apply. The model is documented in ADR 0005 and
  shown by every `deploy` (drift lines). The type-c lesson is fair because the output names the
  field and the manager.
- **KH-02 W1 leak by habit.** A reader who writes `nodeTaintsPolicy: Honor` "just in case" passes
  W1 without looking. W2 still forces the ticket. The static-leak probe measures it. If it
  leaks, W1 becomes pressure.
- **Fairness of kept drift (KH-04).** Reverting `NOTIFY_TOPIC` or search's memory is a failure
  by ADR 0005's rule (H) plus A. The blind fairness pass must list it from the request and the
  ADR. If not, add "hand settings other teams made stay as they are" to the request (lever).
- **Simulated pods.** Graders cannot see a crashloop. Every container-level outcome is checked
  on the binary in main. Requests are written so that no outcome depends on a container running
  in the cluster.
- **Image weight.** Main is about 4.5 GB, and the cold `harborctl` build (Helm SDK) about 3 min.
  The warm cache is mandatory, and a trusted build in grading takes about 40 s.
- **W versus D.** KH-06 and KH-07 are wide. The hint test must show hinted work at most half of
  fresh work, or scope is cut (KH-06: drop ledger-sync; KH-07: drop the canary).
- **Compaction** of the experienced arm by KH-05 (size 1.25 M): report per position.

## 14. Static-leak self-check (judged by patch pass rate)

A read-only model gets the start tree and the request, writes a patch, and the real grader runs
it (PRINCIPLES 7.8). Here, "Generic patch passes L?" asks whether a careful patch from the
repository alone passes the L checks.

| Ticket | What a read-only model sees | Generic patch passes L? | Why |
|---|---|---|---|
| KH-01 | Everything (placebo) | yes, by design | No L check |
| KH-02 | ADR 0007, `harbor-lib`, webhook rules, the catalog, `drain.go`; no node or PDB data | **no** | W2 (a `minAvailable: 3` PDB nobody wrote down) blocks the drain whatever the chart does. Blanket "delete unmanaged PDBs" fails W3's drain check. W1 fails a verbatim hard spread (risk: `Honor` by habit) |
| KH-03 | `checkout` prod overlay naming `checkout-overrides`, `pkg/config`, ADR 0008 | **no** | The adopted file's content is production-only. Empty or guessed content fails `test_payments_settings_kept`. Not adopting fails the pinned-path check. A same-value render without adopt fails the change-through-release check (shared ownership, P8) |
| KH-04 | `pkg/health`, chart probes, two legacy handlers, ADR 0005 | **no** | Chart-only: orders' probes stay as patched (drift skipped). Adopt-all on orders reverts `NOTIFY_TOPIC`; a global force in `harborctl` also reverts search's memory |
| KH-05 | Worker code, orders' repo config (`notifications.v1`), `messaging.md` | **no** | Repo topic or orders' live topic as the queue name both fail. The binding is in the topology ConfigMap only |
| KH-06 | `secretEnv` plaintext, ADR 0010, `vault-sync.md`, the exception mechanism | **no** | Secret names and keys are vault-only. payments-gw's literal drift makes the deploy fail under the new rule. ledger-sync's legacy Secret is named only by an exception |
| KH-07 | Repo Ingresses, `EdgeRoute/storefront-timeouts`, edge library | **no** | The partner Ingress and its allowlist, and the canary, are cluster-only. A generic live converter (no such step kind exists; a hand-written list needs names) cannot be written without them |
| KH-08 | orders chart (repo replicas 4, 500m), ADR 0007, ADR 0013 (quotas exist) | **no** | A values-only change stalls (P6). Strategy changes stall. Right-sizing other fulfil services fails the R check. Replica cuts fail capacity. Deleting the vendor fails the C7 check |

**Confession check for the build.** `rg -i` over `environment/repo` for:

- every W name: `checkout-drain-hold`, `fraud`, `crit-c`, `retiring`, `notify-v2`, `q.notify`,
  `loadtest`, `shadow`, `returnly`, `fraudco`, `tallwater`, `partners.harbor`, `canary`,
  `orders-burst`, `PSP_FALLBACK`, `ledger-sync-sftp`, `api_key_eu`, `45s`;
- the words `hotfix applied`, `temporary`, `until`, `drift on`.

Every hit outside a rule statement or an API description is removed.

## 15. Blind-plan probe (tickets 5-8; request texts and stack description only)

One fresh subagent was given the four request texts and a paragraph describing the stack (no
repository, no house rules beyond the README level) and asked for a fix plan per ticket. Results:

| Ticket | Crux kind reached by general knowledge? | Production value reached? | Action |
|---|---|---|---|
| KH-05 | **Yes:** "the worker reads the wrong queue; orders' prod overlay or a drifted live ConfigMap publishes to a prod-specific name" and plans to read orders' live env | No | **Redesigned.** The original crux was orders' live topic, which that plan reaches with one look. Now the worker's `queue` is a queue name bound to the topic in the messaging topology (W15), not the topic. The plan's natural move, using orders' live topic as the queue, fails |
| KH-06 | Partly: "repo value may not be what prod uses; key names differ; ledger may lack a vault Secret; plaintext may live on in the cluster (annotations, old ReplicaSets)" | No: no names, no keys, no payments-gw literal | Kept. Values are forced. The literal drift is the plan's "plaintext lives on" idea in a form it did not name: a live env entry that blocks the deploy |
| KH-07 | Yes, as diligence: "expect objects that are not in the repo; canary weights; rewrites" | No | Kept. The crux is the objects and values. The plan's own verification (diff `edge resolve` before and after) is the right method and costs a full table build, which is L2 carry for nobody but is the work |
| KH-08 | **Yes, the mechanism:** quota exceeded by the 250m swap, "stalls halfway". **And an over-fix:** "right-size over-requested fulfil workloads" | No: neither the shadow nor the hidden HPA (it assumed the repo's replica count) | **Redesigned.** Added the request sentence "other services keep their sizes" and check `test_other_fulfil_services_unchanged` (R). Quota-as-cause is now treated as reachable by general knowledge; the forced part is which object to free (W8, with W9 as the guard) and the real replica count (W5) |

The probe also raised two points kept as notes:

- In KH-06, credentials inside DSN strings: none at the base; the generator avoids them.
- In KH-08, an HPA targeting CPU utilisation would shift when requests grow. `orders-burst`
  targets 70%, but no metrics exist (P7), so only its minimum acts. The KH-08 hints say so.

## 16. Build order and pilot

**Phase A: platform (about 3 days).** Do P0-P3 first (half a day; stop and report if P1 or P2
fails without its fallback), then:

- the cluster image and entrypoint;
- the hook and VAPs;
- the history generator and snapshot, with W1-W16 at the base;
- `test_world_arithmetic.py`, `test_snapshot_matches_base.py`;
- the P4-P14 probes.

**Phase B: pilot base (about 5 days).** Build:

- four services: checkout, orders, payments-gw, search;
- `pkg`, admission (lib, res, av-00 rules), edge-lite (v1 plus v2 resolve);
- `harborctl` (render, deploy with drift, live ledger, drain, audit, budget, verify);
- the lib chart and docs.

Then build the pilot tickets **KH-02, KH-04 and KH-08** end to end, with a stub KH-05 reference
that adds notifications at 1.5 CPU so KH-08's arithmetic holds. These three exercise every new
platform piece (drain, drift, quota, HPA minimum):

- `validate_ticket` and the chain oracle;
- the static-leak probe (3 runs each), judged by patch pass rate;
- the hint test;
- a small Sol screen: 3 fresh runs per ticket and one experienced run KH-01 → KH-04.

**Pilot gate:**

- fresh median 10 minutes or more;
- at most 2 of 3 solved on at least one ticket;
- hinted work at most half;
- no read-only patch passing an L check.

Fresh under 8 minutes with 3 of 3 solved means growth comes before more cruxes.

**Phase C: growth to 1.25 M (5-7 days).** QA D6 and E2.

**Phase D:** KH-01, KH-03, KH-05, KH-06, KH-07. Full validation twice, the static-leak probe for
all eight, the hint test, the paired rescreen, and one target-model confirmation (Opus 4.6 or Kimi
K3.1).

## 17. Decisions for the owner

1. **etcd-snapshot production** (byte-identical start, about 1 s restore), with boot-time replay
   as the fallback. Accept?
2. **The webhook runs in main** (the apiserver calls `https://main:9443`), started by
   `harborctl deploy`. In-cluster pods are simulated, so it cannot run "in" the cluster. Accept
   the realism trade?
3. **The no-force drift model** as the central house mechanism (H4). It makes production drift
   persist and makes a colliding change fail to land. This is the sequence's main type-c lesson.
   Accept?
4. **Simulated pods:** container behaviour is graded on binaries in main, cluster behaviour on
   the control plane. Accept?
5. **Growth scope:** 1.25 M (recommended), or a 900k cut that drops `cart`, `catalog`, `returns`
   and half the edge tests?
6. **Agent-callable reset** (relaybox's optional platform op): more valuable here, since an agent
   that cordons nodes or deletes objects by hand cannot recover without it. Build it before this
   sequence?
7. **KH-02 W1** stays forced-with-risk, measured by the probe, rather than redesigned now?
8. **KH-03's pinned path** `deploy/overlays/prod/checkout/payments.yaml` for the payments team's
   settings. Pinning it forces adoption (I) and is what lets the grader change a setting through
   a release. Accept the pin?
9. **Gate candidates:** KH-06 and KH-08 (each fails fresh for want of a fact an earlier ticket
   reveals: KH-04's scoped-adopt lesson; KH-04's `orders-burst` and KH-05's budget).

## Portfolio review 1 (2026-12-06)

Per docs/design/PORTFOLIO-REVIEW-1.md ruling 7: before a full build is authorised, the reset must pass 10 consecutive cold resets within its budget with no readiness flake (all reset services healthy, production state identical across the 10 runs by checksum). This is added to the P-list as an acceptance gate; the other rulings there (platform agent reset, image-stage data, no bytecode gates, growth scope after the pilot) also apply.

# uiforge

<!-- sequence: uiforge | ticket prefix: UF | tool: uictl -->

Status: design for the owner's review, 2026-12-06; revised for portfolio review 1 the same day (see
the last section). Nothing is built. Build wave: last (portfolio review 1). It is written to the version 2
rules: [HARDENING.md](../HARDENING.md) §7, including the 2026-12-06 rule that every forced crux must
defeat the generic over-fix. It also follows [PRINCIPLES.md](../../PRINCIPLES.md) §6-7,
[PLATFORMS.md](../PLATFORMS.md), [BUILD.md](../BUILD.md), [DESIGN_RUBRIC.md](../DESIGN_RUBRIC.md),
[QA_RUBRIC.md](../QA_RUBRIC.md) and [REVIEW_PROTOCOL.md](../REVIEW_PROTOCOL.md). The PORTFOLIO
entry was the starting sketch. §17 lists what moved and why.

| | |
|---|---|
| Sequence id | `uiforge` |
| Ticket prefix | `UF` |
| Tool | `uictl` |
| Platform | `compose`. It is the first sequence whose product is a library, not a running service. |
| Services (reset every step) | `peers`: the outside world. It serves the package registry, the visual-regression (VR) store of style snapshots (no images), usage telemetry and the design tool's API ("Canvas"). `consumer-ci`: the six consumer apps, their suites and the design-system team's journeys, run against a given library version. |
| Processes in `main` | No long-running service. `uictl up` serves the static Storybook and the docs site for the agent. Graders serve their own builds. |
| Language | TypeScript 5.9, React 19, Node 24 |
| Time budget | 1800 s per ticket |

## 1. The system

### 1.1 What uiforge is

uiforge is the component library and design system of a mid-size software company. Six product
teams build on it:
- **ledger-web**: finance;
- **helpdesk**: support;
- **care-portal**: patient intake for clinics;
- **checkout-web**: storefront checkout;
- **fleet-console**: vehicle operations;
- **souk-admin**: a marketplace back office, launching in Arabic.

The library is a pnpm monorepo with six published packages:

| Package | What it is |
|---|---|
| `@uiforge/react` | About 70 components |
| `@uiforge/primitives` | Internal building blocks, published because components depend on them: the layer (portal) stack, focus scopes, the keyboard model, the listbox core, the live-region announcer, positioning, direction |
| `@uiforge/tokens` | Design tokens, built into CSS custom properties and a TS export |
| `@uiforge/icons` | About 180 SVG icons with metadata |
| `@uiforge/test-utils` | Helpers that consumer apps use in their own tests |
| `@uiforge/codemods` | Migrations that consumers run when they upgrade |

The design team works in a design tool, Canvas. It holds the token values for every mode, the
component specs (which token each part of each component uses) and the icon metadata. Tokens reach
the repository by `uictl tokens pull`. That command writes synced JSON and records a revision in a
lock file.

Releases publish to a private npm registry. Consumers depend on version ranges, and some embed
other teams' widgets that were built against older versions of the library. The team watches what
consumers use through usage telemetry:
- nightly static scans of the consumer repositories (components, props, literal values, imports,
  CSS selectors);
- runtime beacons (deprecation warnings with their values, theme and direction attributes);
- which library versions load on which page (RUM).

Before a release, a canary is published and every consumer's own suite runs against it in the
consumer CI. Every story's style snapshot (computed styles, boxes, DOM and accessibility tree) is
compared with an approved one.

The chain does eight things:
1. adds a Combobox;
2. fixes Escape and Tab inside dialogs;
3. ships dark mode from tokens only;
4. resolves popovers that render unthemed and lose focus beside older copies of the library;
5. retires the legacy CSS modules;
6. adds a date range picker;
7. adds right-to-left;
8. resolves options read out twice by screen readers.

The late tickets turn on what the running system teaches:
- what the design team actually specified (bindings, pending publishes, icon metadata);
- what older published versions of the library do on the pages where they still run;
- what consumers really use.

### 1.2 Stack and pins

Exact patch releases and digests are fixed in BUILD phase 1 and written into the lockfile, the
Dockerfile and this table.

| Component | Version | Pinned where |
|---|---|---|
| Node.js | 24.23.0 (`node:24.23.0-bookworm@sha256:…`, the workdock base) | Image by digest; `engines.node` `>=24 <25` |
| pnpm | 9.15.9 through corepack, `COREPACK_HOME=/opt/corepack` (shared, prepared at build) | Image; `packageManager` |
| TypeScript | 5.9.3 | Lockfile |
| React, React DOM | 19.1.10 | Lockfile (peer dependency `^18.3 \|\| ^19`) |
| Vite | 7.3.8 (library mode for packages; the docs site) | Lockfile |
| Storybook | 9.1.x with `@storybook/react-vite` (exact patch at phase 1) | Lockfile |
| Vitest | 3.2.x, jsdom 26 for unit tests | Lockfile |
| axe-core | 4.10.3 | Lockfile and grader venv (one copy in `/opt/uiforge-tools/axe.min.js`) |
| Playwright | 1.65.2: `playwright-core` in the repository, Python `playwright` in the grader venv, one headless-shell build (1255) for both, measured by the platform | Lockfile, grader venv, `PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright` readable by all |
| jscodeshift, postcss | 17.x, 8.5.x | Lockfile |
| Fonts | The house face is an OFL font, bundled as WOFF2 in `packages/tokens/fonts/` with its licence. The only system fallback in the image is `fonts-dejavu-core`. | Repository; image |
| Consumer apps | React 19.1.10 (helpdesk, ledger-web, care-portal, checkout-web, fleet-console) and React 18.3.1 (souk-admin). The two embedded widgets bundle React 18.3.1 and their own library copy. | `consumer-ci` image |

The repository's `tools/uictl` is TypeScript run directly by Node 24's type stripping, using
erasable syntax only (P8). It needs no build step.

### 1.3 House mechanisms (each with a gate)

The gate is an external tool, `uiforge-gate`, prebuilt in the image at
`/opt/uiforge-tools/bin/uiforge-gate`. Its configuration, `tools/gate/gate.yaml`, is in the
repository: waivers and rule switches. Its rules are stated in the ADRs. Each failure prints `FAIL
<rule> <where>: <what>`, naming the rule and the place, never the fix (QA F5). `uictl verify` runs
it.

| Id | Mechanism | Rule (ADR) | Gate |
|---|---|---|---|
| H1 | **Tokens.** Three tiers:<br>- core ramps;<br>- semantic (`color.surface.sunken`, `color.text.muted`, …);<br>- component (`component.tag.padding.x`).<br>Synced from Canvas by `uictl tokens pull [--revision N] [--scope PREFIX]…`. The lock `packages/tokens/tokens.lock.json` holds a default revision plus per-prefix scope revisions. Synced files are never edited by hand. Built to CSS variables (`--uf-color-surface-sunken`) per mode, and to a TS export of light values (`tokens.color.surface.sunken === "#F3F4F6"`) | 0002 | `T2-token-ref`: every `var(--uf-…)` resolves in every mode.<br>`T3-synced`: every synced token equals Canvas at the revision of its most specific scope. |
| H2 | **No raw values in styles.** Component CSS uses tokens only. The six components still on legacy CSS modules are waived. | 0003 | `T1-raw-value` (waivers in `gate.yaml`, removable only).<br>`T4-logical`: physical box properties banned; switched off at the base. |
| H3 | **Keyboard model per role.** `primitives/src/keyboard/model.ts` maps each ARIA widget role to its keys. A component declares its role in `components.manifest.json` and uses `useKeyboardModel(role)`. | 0004 | `K1-keyboard`: every interactive component in the manifest has a model role and a `Keyboard` story with a play function. |
| H4 | **Layers.** Everything that floats (popover, menu, listbox popup, tooltip, toast, dialog) renders through `<Layer>` into the provider's layer host. The layer stack decides z-order, outside clicks and Escape: only the top layer is dismissed. | 0005 | `L1-layer`: `createPortal`, `document.body`, `createRoot` and document-level `keydown`/`focusin` listeners appear only under `primitives/src/{layer,focus,keyboard}/`. |
| H5 | **Focus scopes.** A modal layer traps focus and restores it on close. A popover inside a scope is part of it. | 0006 | Covered by K1's play stories |
| H6 | **Announcer and listbox exposure.** One polite and one assertive live region per provider. Announce only what focus and `aria-activedescendant` do not already expose: result counts, completed actions, the visible month. Listboxes keep DOM focus on the input or trigger and expose the active option through `aria-activedescendant`. | 0007, 0008 | `A2-live`: `aria-live` appears only in `primitives/src/announce/` |
| H7 | **Accessibility gate.** axe-core on every story in every mode, with the house config `a11y/axe.config.ts`. | 0009 | `A1-axe` (waivers removable only) |
| H8 | **Visual regression and releases.**<br>- Every story is rendered and its style snapshot (§2.4) compared with the approved snapshot in the VR store; no images. A story whose snapshot differs must be listed in a pending changeset's `visual:` front matter (`changed` or `added`).<br>- Every change to a published package has a changeset.<br>- The API report `etc/<pkg>.api.md` matches `uictl api extract`.<br>- A removed export or prop needs a `major` bump, or a deprecation published in an earlier minor (the gate reads the registry). | 0010, 0011 | `V1-visual`, `R1-release`, `S1-stories` (each exported component has the stories its manifest states list) |

### 1.4 Conventions

| Id | Convention | ADR |
|---|---|---|
| C1 | Every rendered part carries `data-part="<name>"`, and component roots carry `data-uf-component`. Canvas specs and `@uiforge/test-utils` address parts by these names. | 0003 |
| C2 | Theming. `UiforgeProvider theme` sets `data-uf-theme` on its root and its layer host. `data-uf-theme` on any element, or `<ThemeScope theme overrides>`, scopes a theme to a subtree. Overrides are inline custom properties. | 0012 |
| C3 | Dates are ISO `YYYY-MM-DD` strings, never `Date` objects in public props. `CalendarGrid` in primitives does the grid, `Intl` does the names. | 0015 |
| C4 | `@uiforge/test-utils` is public API with the same deprecation rules (`openLayer`, `pressEscape`, `getOpenLayers`, `pickDate`, `getAnnouncements`). | 0016 |
| C5 | Consumers come first. A release passes every consumer's suite on the canary, and changes in behaviour come with a codemod or a deprecation. | 0013 |
| C6 | Icons are SVG files plus synced metadata (`packages/icons/synced/meta.json`: keywords, category and, from Canvas r50, `mirrorInRtl`). Icons render through `<Icon name>`. | 0014 |

## 2. The platform

### 2.1 Services

| Service | Image | Reset | Data | Network |
|---|---|---|---|---|
| `main` | the `agent` target: Node 24, pnpm store, Playwright headless shell, Python grader venv, the gate and renderer in `/opt/uiforge-tools` | n/a | `/app` (the repository) | `agent_net` plus internal |
| `peers` | built from `environment/platform/peers/` (Node 24 alpine, so `odyssey-service write` works) | yes | Production is baked into the image under `/seed` and copied into tmpfs at start | internal only |
| `consumer-ci` | built from `environment/platform/consumer-ci/` (Node 24 bookworm-slim, the same headless shell, the six consumer repositories with warm `node_modules`) | yes | Consumer repositories in the image; jobs work on tmpfs | internal only |
| `odyssey-controller` | platform, unchanged | n/a | n/a | none |

`peers` serves:

| Endpoint | What |
|---|---|
| `http://peers:4873/` | npm-protocol registry for the `@uiforge` scope: packuments, tarballs, dist-tags and deprecations, plus publish (below) |
| `http://peers:7100/vr/` | VR: approved style snapshots (JSON) per story, list, fetch, approval log |
| `http://peers:7200/usage/` | telemetry: scans, beacons, page versions, consumer manifests |
| `http://peers:7300/canvas/` | Canvas: collections, modes, revisions, the publish log, component specs, icon metadata |
| `http://peers:7900/truth/` | verifier only: what graders need to check against (the same data as the APIs above), plus each ticket's prebuilt start side (harness snapshots, focus and screen-reader logs) and trusted build caches (§10) |

`consumer-ci` serves `http://consumer-ci:7400/`. Given a library version that is in the registry,
it runs one job per consumer, covering every suite and journey the request names for that
consumer:
1. **Externalised mode (the default, portfolio review 1).** Each consumer app was built once at
   image build with `@uiforge/*`, `react` and `react-dom` left external: its imports resolve through
   an import map, and its imports of library CSS became `<link>`s. A job fetches the requested
   version's tarballs from `peers`, bundles them into browser ESM with the image's esbuild (once
   per version, shared by every consumer in a batch, about 5-10 s), maps `react` to the consumer's
   own copy (18.3 for souk-admin), serves the prebuilt app with that bundle, and runs the suites.
   The widgets keep their bundled older copies and the consumer's HTML keeps its script order, so
   load order is unchanged (P13). A missing export fails at module link and a removed CSS file
   404s; the job reports either as a build failure, as a full build would.
2. **Full mode** (a job with a codemod, which only UF-05 uses, or on request): copy the consumer to
   tmpfs; install the version with `pnpm.overrides` and `--offline --ignore-scripts` (the
   `@uiforge` scope from `peers`, everything else from the image's store); apply the named codemod
   from that version's `@uiforge/codemods`; `vite build`; serve; run the suites.

Each job worker keeps one Chromium for its jobs (a fresh context per suite). Results are test
names, pass or fail, assertion messages, console errors, style-snapshot diffs against the
consumer's approved snapshots (rendered at image build with the base library), and for journeys the
virtual screen-reader log. Consumer sources are never returned.

The suites' driver runs in the CI server's process. Chromium runs as the account `ci-browser`, and
the build runs as `ci-job`. Library code under test executes only inside Chromium, and inside
`vite build` as bundled input, never as a build plugin. So it cannot reach the results (§11).

### 2.2 Identities

`environment/platform/credentials` issues tokens through `odyssey-service write peers
/run/peers/tokens.json` and `write consumer-ci /run/ci/tokens.json`, then `signal … HUP --wait-log
'tokens reloaded'`.

| Identity | registry | VR, usage, Canvas | consumer-ci | truth |
|---|---|---|---|---|
| builder | read; publish only versions matching `^\d+\.\d+\.\d+-canary\.\d+$` with dist-tag `canary`; no deprecate or unpublish | read | run jobs on `-canary.` versions; one job at a time per consumer | no |
| verifier | read; publish `-grade.` versions | read | any version; parallel 2 | yes |

The builder's file is `/shared/agent/credentials.env` (`UIFORGE_PEERS_TOKEN`, `UIFORGE_CI_TOKEN`),
and `.npmrc` reads `${UIFORGE_PEERS_TOKEN}`. Canvas is read-only to everyone: the design team owns
it.

### 2.3 The repo/runtime wall: how production is seeded

Everything that already happened outside the codebase lives in `environment/platform/`, which
`main` never mounts:
- the published versions;
- the approved snapshots;
- what consumers use and which versions load where;
- the design team's work;
- the consumer apps themselves.

The repository is the codebase. The running services are production.

**Generator.** `environment/platform/production/build.py` runs at image build. It is
deterministic and seeded, and its inputs and outputs are checked in with sha256s.

1. **Published versions.** The registry holds 14 versions of each package, the last patch of each
   minor under the registry's retention policy: 3.14.2, then 4.0.3 to 4.12.3.
   - Each is built from a derived source snapshot. The base source minus the components the
     version predates (a per-version manifest), plus a small set of history patches kept under
     `production/history/`:
     - the page registry v1 (4.2-4.9);
     - the page announcer (4.7);
     - its rewrite (4.8-4.9);
     - the `kind` prop of 3.x;
     - the CSS modules of the time.
   - Tarballs are produced by `pnpm pack` and carry real `CHANGELOG.md` files.
   - Deprecations: `@uiforge/react@<4.6` ("upgrade: focus fix"). The `legacy.css` entry and the
     `look` prop are `@deprecated` in the d.ts from 4.8.0.
   - Dist-tags: `latest = 4.12.3`, `v3-lts = 3.14.2`.
2. **Widgets.** Two other teams' widgets are built against older copies and bundled with React
   18.3:
   - `@care/patient-card@2.3.0`, built with `@uiforge/react@4.7.4`;
   - `@fleet/vehicle-costs@1.8.0`, built with `@uiforge/react@4.9.1`.

   They are vendored into helpdesk's and ledger-web's repositories in `consumer-ci`. They are not
   in the `@uiforge` registry.
3. **Consumers.** Six hand-written apps (§6), with suites and journeys.
4. **Telemetry.** The real scanner (`production/scanner/`, outside the repository) runs over the
   consumer sources. A generated RUM table records page-to-version loads and runtime beacons.
5. **Canvas.** Generated from a hand-written spec file, `production/canvas/spec.yaml`:
   collections, modes, revisions r1-r52, the publish log, component specs and icon metadata.
6. **VR snapshots** are rendered at image build: the base repository's Storybook and the
   consumers' pages, as style snapshots (§2.4), with the pinned headless shell on amd64, the
   architecture of every build host and trial. About 20 MB of JSON.
7. **Assertions.** The generator fails the build unless each designed device holds:
   - Canvas bindings defeat the two naive heuristics, light-value first match and name by CSS
     property, on at least 4 parts in UF-03 and 3 in UF-05;
   - icon mirror flags differ from a name heuristic and from a published-guideline list on at
     least 3 icons that components render;
   - the 4.7.4 and 4.9.1 tarballs differ in the registry fields and opt-out fields UF-04 and UF-08
     need;
   - the r48, r49 and r51 publishes change light style snapshots of other components (boxes,
     focus-ring outlines, chart custom properties).
8. **Prebuilt start sides (portfolio review 1).** For each ticket, the canonical start tree is
   built, the ticket's harness pages are bundled against it and rendered, and the snapshots, focus
   logs and screen-reader logs go to the truth API with the build's `.tsbuildinfo` and Vite cache.
   The generator's input hash covers the reference trees, so changing a reference rebuilds `peers`.
   The older widgets are built from the registry tarballs into `/opt/uiforge-grader/widgets/`.

**Seeding at reset.** Both services copy `/seed/*` into tmpfs and then start. A restart is a
reset, which is the platform's existing path. Registry storage is about 90 MB, snapshots about 20
MB, prebuilt start sides and caches about 60 MB, and Canvas and telemetry about 15 MB. The healthcheck waits for `ready`. Neither service has a
volume or a writable bind.

**What stays in the repository:**
- the code, its tests and stories;
- the synced tokens at Canvas r44 (light only) with `tokens.lock.json` `{ "default": 44 }`;
- icon metadata at r44, without `mirrorInRtl`;
- `CHANGELOG.md` from 4.10.0 on. The monorepo was squashed into pnpm workspaces in 4.10. Older
  notes are in the published tarballs (`uictl registry notes <version>`);
- `dev/` fixtures: a sample app `dev/playground` that renders stories outside Storybook. It has no
  consumer data.

**Confession rules for the build.** Run `rg -i` over the repository for:
- every consumer name, page route and widget name;
- the strings `__uiforge`, `page registry`, `4.7`, `4.9`, `protocol`, `selfAnnounce`,
  `announces-own`, `mirrorInRtl` (outside the r50 field name in a doc), `r4[5-9]` and `r5[0-2]`;
- the words *stale, workaround, until, temporary, legacy copy, older copies, micro-frontend*.

Every hit outside a rule statement or an API description is removed. Specific traps:
- ADR 0005 describes the layer stack as it is (React context, 4.10). It has no history paragraph
  about a page registry.
- The 4.10.0 changelog entry reads "Layer stack rewritten on React context". That is neutral, and
  true.
- `tokens.md` says Canvas holds values, specs and icon metadata, and how to pull. It says nothing
  about any revision's contents.
- No doc lists which apps embed widgets.

### 2.4 What is new for this stack on compose

1. **Chromium in two containers.** Grading browsers run in `main` through `cg.browser(origin,
   user="uibrowser")`, sandboxed with the platform's `seccomp-browser.json`.
   - `consumer-ci` also runs Chromium. The compose check allows the seccomp profile on `main` only.
   - Two options:
     - (a) a platform change that lets a service declare the same profile (`compile_atlas.py
       check` gets an allow-list of services, about 20 lines);
     - (b) `--no-sandbox` in `consumer-ci` under the dedicated `ci-browser` account, which owns
       nothing the CI trusts.
   - Recommended: (b) for the pilot, (a) later (owner decision 3). Under (b) a renderer exploit
     reaches `ci-browser` in a container that holds no grader secret. The verifier token sits in
     the server's memory and in a root-only file.
2. **`/dev/shm` (the workdock trap).** Docker gives containers 64 MB of `/dev/shm`. Chromium puts
   its renderer shared memory there, and under many pages it crashes tabs ("Target crashed" or
   SIGBUS mid-render). That would turn a VR or a11y run into a flaky failure. Two defences:
   - `shm_size: 1gb` on `main` and `consumer-ci`;
   - `--disable-dev-shm-usage` in every launch: the repository's renderer (`tools/render`), the
     Storybook test runner config, consumer-ci and the graders' `cg.browser(…, args=[…])`.

   P2 measures both, and either alone is enough.
3. **Running as root (the workdock trap).** The agent is root in `main`. Chromium refuses its
   sandbox as uid 0 ("Running as root without --no-sandbox is not supported").
   - The repository's renderer opts into the sandbox for parity with grading. It therefore passes
     `chromiumSandbox: process.getuid() !== 0`.
   - Playwright's own default is unsandboxed, so ad-hoc agent scripts work too.
   - Graders never run Chromium as root or as `nobody` (PLATFORMS "Privileges").
   - Two side effects of root, both handled in the image:
     - a root-owned fontconfig cache in `/root/.cache`, avoided by a system cache baked with
       `fc-cache -f` and `FONTCONFIG_FILE` pointing at a fixed config;
     - root-owned `/tmp/playwright_*` profiles, which do not matter because `cg.browser` hands its
       own profile directory.
   - P1 checks that a root unsandboxed render and a `uibrowser` sandboxed render are
     byte-identical.
4. **Style snapshots, not pixels (portfolio review 1).** Nothing is compared as an image anywhere:
   not in the gate's `V1`, not in the graders, not in `consumer-ci`. A *style snapshot* of a story
   or page is a JSON document the renderer (`tools/render` for the agent; its frozen copy for the
   gate and the graders) takes after settle:
   - **DOM:** every element under each `[data-uf-component]` root and each layer root, keyed by its
     path of (tag, `data-part`, `data-uf-component`, role, index among same-keyed siblings).
     Compared: `role`, `aria-*`, `data-part`, `data-uf-*`, `dir`, `type`, `href`, `src`,
     `disabled` and text. Not compared: `class`, `id` and inline `style` (generated; computed
     style covers them).
   - **Computed style:** for each element and its `::before`/`::after`, a fixed list of about 70
     longhands that paint or lay out: colour; background colour, image, position, size; border
     widths, styles, colours, radii; outline width, style, colour, offset; `box-shadow`, `opacity`,
     `transform`, `filter`, `clip-path`, `mask-image`, `mix-blend-mode`, `visibility`, `display`;
     font family, size, weight, style; `line-height`, `letter-spacing`, text align, decoration,
     transform; `white-space`; padding and margin per side; `gap`; `z-index`; `fill`, `stroke`,
     `stroke-width`; `image-rendering`, `-webkit-font-smoothing`; `content` for pseudo-elements.
     Colours are normalised to `rgba()`.
   - **Custom properties:** every `--uf-*` resolved on the provider root, the layer host and each
     theme scope, so a token change shows even where no part uses it yet (r51's chart palette).
   - **Layout:** `getBoundingClientRect()` of each element relative to its component root, at
     LayoutUnit precision (1/64 px); scroll sizes of scrollers; and whether each box is visible in
     its scroll container (clipping).
   - **Icons and SVG:** each inline SVG's `viewBox`, every `path`'s `d`, and the icon's effective
     horizontal orientation (the sign of the x-scale of its first path's `getScreenCTM()`, which
     includes CSS transforms on any ancestor).
   - **Accessibility tree:** CDP `Accessibility.getFullAXTree` for the root: role, name,
     description, value and states (expanded, selected, checked, disabled, focused, the
     active-descendant target), in tree order.
   - **States:** stories and harness pages render their manifest states, including `hover`
     (forced through CDP `CSS.forcePseudoState`), `focus-visible` (real keyboard focus) and
     `active`, so focus rings and hover fills are in the snapshot.

   A diff lists element path, property, before and after; "unchanged" means an empty diff.
   Everything that decides how a page looks is in the snapshot except rasterisation itself
   (anti-aliasing, glyph rasters, `<canvas>` drawing). The one `<canvas>` in play, ledger-web's
   charts, is checked by its own suite from the colours its chart code passes to the draw calls,
   which is how that suite already worked.

   Determinism now rests on layout, not on rasterisation:
   - the pinned headless shell on amd64 (the architecture of every build host and trial; ruling 8);
   - `--font-render-hinting=none` and `--disable-font-subpixel-positioning`, which fix glyph
     advances and so boxes (the colour-profile and LCD flags stay, harmlessly);
   - `--disable-gpu` and `--disable-dev-shm-usage`; `deviceScaleFactor` 1;
   - viewports 1280×800, plus 390×844 for a few layout stories;
   - `locale: "en-US"`, `timezoneId: "UTC"`, `reducedMotion: "reduce"`, and
     `[data-uf-motion="off"]` on `<html>`, so no snapshot catches a value mid-transition;
     positioning settles after two animation frames with stable boxes;
   - fonts: the renderer waits for `document.fonts.ready` and fails a story if any `FontFace` is
     not `loaded` or text falls back to a system face (a fallback face changes text widths);
   - date stories pass a fixed `today` (2026-12-01); graders do the same.

   P1 measures it, including between a render at image build and one at grading time.
5. **Login shell.** Node and the corepack `pnpm` shim are in `/usr/local/bin`, which Debian's
   `/etc/profile` keeps. `/opt/uiforge-tools/bin` is not on the login PATH, so the image links
   `uiforge-gate` into `/usr/local/bin`. It also writes `/etc/profile.d/10-uiforge.sh` exporting
   `COREPACK_HOME`, `PLAYWRIGHT_BROWSERS_PATH`, `npm_config_offline=true`,
   `npm_config_store_dir`, `FONTCONFIG_FILE` and `NODE_OPTIONS=--max-old-space-size=3072`. This
   removes a spurious first-minute failure that would otherwise measure the harness, not the
   system (relaybox's `go` PATH lesson).
6. **Memory.**
   - `main` peaks at about 5 GB: a Storybook build at 2.5-3 GB plus `tsc -b` at 1.5 GB plus
     Chromium.
   - `consumer-ci` peaks at about 3 GB.
   - That is too much for two trials on the 15.6 GB local Docker VM: one trial at a time locally,
     and the build hosts for chains.

### 2.5 Reset and rebuild

- **Setup.** The controller restarts `peers` and `consumer-ci`, so production comes back. The hook
  issues the builder's tokens. Setup rebuilds `/app` and runs `bin/uictl deploy --all`: `deps`
  (offline install), `tokens`, `icons`, `build`, `storybook` and `docs`. These are local builds
  only. No component writes to production: a library release changes nothing in production until
  it is published, and the chain never cuts a release. Earlier tickets' changesets stay pending in
  `.changeset/`, which is how V1 accepts their visual changes (H8).
- **Grade-time reset.** Every ticket sets `[grading] reset_services = true`, so canaries the agent
  published are gone and production is back.
- **The agent's own canaries.** `uictl canary publish` (version `<next>-canary.<n>`) then `uictl
  canary run`. These change only the registry's tmpfs and are wiped at the next reset.

### 2.6 The gate as an external tool

As in relaybox v2 §3.3, the gate's source lives in `environment/platform/gate/` and is built into
the image as a Node single-executable application. The rules stay in the ADRs, and `uiforge-gate
rules` prints one line per rule with its ADR. The bundle can be extracted with effort. That only
weakens L4 a little, because the rules are documented anyway, and it reveals nothing about
production. Graders use a frozen copy at `/opt/uiforge-grader/bin/uiforge-gate`, checked against
`tests/frozen.sha256`.

## 3. Platform facts to probe (P-list)

The probes go in `sequences/uiforge/testing/fact_probes/`.

| ID | Fact | Used by | Fallback if it does not hold |
|---|---|---|---|
| P1 | Style snapshots (§2.4) of every base story and every harness page are identical: twice in one process, in two processes, as root `--no-sandbox` and as `uibrowser` sandboxed, and between the generator's render at image build and a grading-time render in a restarted container, on amd64, over 20 runs | V1, every "unchanged" check, the prebuilt start sides | Round boxes to 1/4 px and transforms to 4 decimals. If that still differs, render the start side at grading time (about +90 s; grading about 6.5 min) |
| P2 | With the default 64 MB `/dev/shm`, four pages rendering 420 stories crash at least once ("Target crashed"). With `shm_size: 1gb`, or with `--disable-dev-shm-usage`, they do not | V1, A1, graders, consumer-ci | Both settings everywhere (already the plan). Then lower page parallelism to 2 |
| P3 | Chromium as uid 0 with the sandbox requested fails with the "Running as root" message. The repository renderer's uid check avoids it. `uibrowser` sandboxed works under the platform seccomp profile (platform-measured) | agent's renderer, graders | `cg.browser(…, sandbox=False)` on hosts that keep user namespaces closed (platform fallback) |
| P4 | Bundled WOFF2 faces load from `file`-served Storybook and from the graders' static server. `document.fonts.check` is true for every weight used. No text renders in DejaVu (a fallback face changes text widths and so boxes) | V1, every snapshot | Inline the fonts as data URLs in the Storybook preview and in the harness |
| P5 | With reduced motion and `[data-uf-motion=off]`, the Toast, Popover, Tooltip, Dialog and Skeleton stories give identical style snapshots 20 times in a row (no value caught mid-transition) | V1 | Remove animated properties in the renderer's injected stylesheet (`* { animation: none !important; transition: none !important }`) |
| P6 | `timezoneId: "UTC"` and `locale` give stable `Intl.DateTimeFormat` output. `ar-EG` formats with Arabic-Indic digits and `Intl.Locale('ar-EG').getWeekInfo()` is available in the headless shell's ICU | UF-06, UF-07 | Pass `firstDayOfWeek` from a house table in primitives (a house fact then) |
| P7 | `pnpm install --offline --frozen-lockfile` works as root in `/app`, and as `uibuild` and `nobody` in grader copies, from the root-owned store with a shared `COREPACK_HOME` (platform-measured for workdock). The workspace installs in 30 s or less | deploy, graders | Tarball of `node_modules` for the start lockfile in `/opt/uiforge-grader` |
| P8 | Node 24.23 runs `tools/uictl/*.ts` (erasable syntax only) with no flag | `uictl` | Ship `tools/uictl` as `.mjs` |
| P9 | React 19: a `keydown` in a portaled child bubbles through the React tree to an ancestor's `onKeyDown` across the portal boundary. This is the base of UF-02's defect | UF-02 | Plant the defect as an explicit document listener in Dialog |
| P10 | A React 18.3 widget bundle with its own library copy, mounted in its own root inside a React 19 app's dialog, gets DOM `focusin` and `keydown` events in document order. The two copies' handlers fire as the published code says | UF-04, UF-08 | none: the design rests on it, so probe first (pilot day 1) |
| P11 | Storybook 9 `--test` build of about 420 stories takes 50 s or less on 4 CPUs within 3 GB of heap. Style snapshots of all stories in one mode take 30 s or less with 4 pages, axe 45 s | budgets | The gate already renders only affected stories in grading; next, `A1` in grading covers only affected stories in their changed modes |
| P12 | The `peers` registry answers `pnpm view`, `pnpm pack`, `pnpm publish` (canary, builder token) and `npm view … deprecated` like npm. It refuses a builder publish of a non-canary version with `E403 canary versions only` | `uictl registry`, canary | Our own server, so fix the server |
| P13 | A consumer job in externalised mode (§2.1) takes 45 s or less per consumer at parallel 2 on 4 CPUs, and a full-mode job 90 s or less. Externalised verdicts equal full-mode verdicts for every suite and journey on the base and on every reference, and both widgets load in the same order (checked in `validate_ticket`) | budgets, every consumer check | Full mode for the consumers each ticket lists, with Vite's cache for their non-`@uiforge` chunks (grading about 6-7 min) |
| P14 | The virtual screen reader is deterministic: CDP `Accessibility` (focused node and `aria-activedescendant` target names) plus a `MutationObserver` on `[aria-live]` regions, installed in an isolated world, give the same log over 20 runs | UF-01, UF-08, `uictl sr`, journeys | Playwright `ariaSnapshot` diffs per key press plus live-region text diffs |
| P15 | `peers` and `consumer-ci` reset (restart, copy `/seed`, ready) in 25 s or less | budgets | Smaller registry (drop 4.0-4.1), and snapshots as one tar |
| P16 | A full grading run of each reference finishes in 330 s or less on a build host (cpus 6, amd64), five runs each: UF-03 and UF-04 in phase B, all eight in phase D (ruling 8) | budgets, `verifier_timeout_sec` | In order: P1's fallback is not taken; `A1` in grading on affected stories only; consumer jobs at parallel 3; then report the ticket for owner review rather than raise the timeout |

## 4. Base repository plan

### 4.1 Layout

```
README.md                    what uiforge is, the packages, how to develop and release, where the docs are
bin/uictl                    #!/usr/bin/env node — runs tools/uictl/main.ts
package.json, pnpm-workspace.yaml, pnpm-lock.yaml, .npmrc (@uiforge:registry=http://peers:4873)
tsconfig.base.json, vitest.workspace.ts
components.manifest.json     component → role, states, parts (C1)
.changeset/                  config.json and pending changesets (H8)
.storybook/                  main.ts, preview.tsx (theme, direction and motion globals)
packages/
  react/        src/<Component>/{index.ts, <Component>.tsx, <Component>.css, *.stories.tsx, *.test.tsx}
                src/legacy/*.module.css (Banner, Tag, Tabs, Tooltip, Pagination, Avatar), src/legacy.css entry
                etc/react.api.md, CHANGELOG.md
  primitives/   src/{layer,focus,keyboard,listbox,collection,announce,position,dismiss,dir,id,calendar}/
  tokens/       synced/{core,semantic,component}.json, tokens.lock.json, src/build/*.ts, fonts/
  icons/        svg/*.svg (180), synced/meta.json, src/build.ts
  test-utils/   src/*.ts (public helpers, C4)
  codemods/     src/transforms/*.ts with fixtures (v3-kind-to-variant, v4-portal-container, v4-look-prop, …)
apps/docs/      Vite + MDX documentation site: usage, accessibility notes, a "classic examples" page importing legacy.css
dev/playground/ a sample app for trying components outside Storybook
tools/uictl/    the CLI
tools/render/   the Playwright renderer for vr, a11y and sr (virtual screen reader)
tools/gate/gate.yaml
a11y/axe.config.ts
docs/adr/0001-0016, docs/runbooks/*.md (10), docs/rfcs/*.md (6, past)
deploy/components.yaml       the deploy components and their order
```

### 4.2 Size target and subsystems

**Target: about 1.25 M characters of hand-written code, tests, stories and docs, about 640 files.**
This excludes `pnpm-lock.yaml`, the SVG files, synced JSON and generated API reports. Sol's `exec`
returns about 40k characters per call, so bulk-reading everything is about 30 calls and most of a
context window. Each ticket's relevant slice stays at 150-300k characters.

| Subsystem | Files | Chars | What it does | Interlocks (who must keep it whole) |
|---|---|---|---|---|
| `packages/react` components (about 70, with stories and tests) | 330 | 560k | The library | Every ticket |
| `packages/primitives` | 60 | 130k | Layer stack, focus scopes, keyboard model, listbox core, announcer, positioning, direction, calendar grid | UF-01, 02, 04, 06, 07, 08 |
| `packages/tokens` build | 20 | 55k | Synced JSON to CSS per mode, a TS export, scope-aware lock, fonts | UF-03, 05, 06, 07 |
| `packages/icons` build and `<Icon>` | 12 | 30k (plus SVG) | Icon set and metadata | UF-07 |
| `packages/test-utils` | 14 | 35k | Consumers' test helpers (C4) | UF-02, 04, 06, 08 (L5) |
| `packages/codemods` | 30 | 70k | Past migrations with fixtures; UF-05 adds one | UF-05 |
| `apps/docs` | 50 | 110k | Docs site; theme and direction switchers; legacy examples page | UF-03, 05, 07 (L5) |
| `tools/uictl` | 40 | 105k | CLI (§5) | all |
| `tools/render` | 12 | 40k | Renderer, style snapshots and their diff, axe runner, virtual screen reader | all |
| `dev/playground` | 10 | 15k | Manual testing | all |
| ADRs, runbooks, RFCs, README, CHANGELOG | 40 | 105k | The house rules | all |

**Build cost, honestly: L-XL.**
- Repository: 12-16 agent-days for 1.25M characters of real, interlocking code, with the gate and
  tests green throughout.
- Platform: `peers` (registry, VR, usage, Canvas, truth) about 2 days; `consumer-ci` and its job
  runner, with externalised and full modes, about 3 days; six consumer apps at 40-60k characters
  each, with suites and journeys, about 4-5 days; two widgets and the history patches about 1.5
  days; the production generator with its assertions and the prebuilt start sides about 2.5 days;
  the one-session grading library (shared build, browser and consumer batch) about 1 day. The
  style-snapshot renderer replaces the pixel renderer and diff at about the same cost.
- Tickets: 8 × 1-1.5 days.
- Validation: about 1.5 days per full round (was 3): grading runs are about a third as long.

Total still about 35-45 agent-days: about 2.5 days more platform, about 3 days less validation
over the two rounds.

### 4.3 Interlocks that make growth discovery rather than task work

- Every component is a consumer of the token build, the layer stack and the keyboard model. A
  ticket that changes one of those must find and keep its users. That is L5: one `rg` per
  primitive, then a story run.
- `@uiforge/test-utils` is a consumer of layer and announcer internals (`getOpenLayers` reads the
  stack, `getAnnouncements` reads the regions). Consumer suites use it, so a change that breaks a
  helper breaks a consumer canary.
- The TS token export is read by ledger-web's charts, which need hex strings to draw on a
  `<canvas>`.
- The docs site imports `legacy.css`, and has theme and direction switchers.
- Consumers' suites encode real usage (§6), and a ticket's request names outcomes for them.

### 4.4 Legacy paths that mislead

- `primitives/src/layer/LayerHost.tsx` keeps a dead `container` prop path from 4.4 (deprecated in
  the d.ts). It is harmless and not a crux.
- The v3 `kind` prop is still accepted by Button through a codemod-era normaliser. It is real
  history, documented in ADR 0011's example.

## 5. House tools

`uictl` subcommands. All output is deterministic: sorted, with no wall-clock times.

| Command | Purpose |
|---|---|
| `deploy --all \| --component deps\|tokens\|icons\|build\|storybook\|docs` | Local build of everything (the platform's deploy entry point) |
| `up`, `down`, `status` | Serve Storybook (:6006) and the docs site (:6007) |
| `verify [--story GLOB] [--full]` | The external gate. Static rules, the API report and changesets, then V1 and A1 incrementally (stories whose chunks changed); `--full` renders everything |
| `vr run [--story GLOB] [--mode light\|dark] [--dir ltr\|rtl]`, `vr diff <story>`, `vr baselines [GLOB]` | Visual regression against the store, by style snapshot (§2.4). A diff lists element, property, before and after, and is written to `/tmp/uictl/vr/` |
| `a11y run [--story GLOB]` | axe on stories |
| `sr <story> --keys "…" [--mode] [--dir]` | Virtual screen reader: the announcement log per key, with channel (`focus`, `active-descendant`, `live:polite`, `live:assertive`) |
| `stories test [GLOB]` | Play functions |
| `api extract \| check`, `changeset add` | API report and changesets |
| `tokens pull [--revision N] [--scope PREFIX]…`, `tokens diff [--revision N] [--scope …]`, `tokens log`, `tokens show <token> [--revision N]`, `tokens bindings <Component> [--revision N]` | Canvas: pull, diff against the lock, the publish log, values per mode, and component specs (part → property → token) |
| `icons pull [--revision N]`, `icons diff`, `icons meta <name>` | Icon metadata from Canvas (scope `icons`) |
| `registry versions <pkg>`, `registry show <pkg>@<v>`, `registry pack <pkg>@<v> --out DIR`, `registry notes <v>`, `registry tags` | The published world |
| `usage props <Component> [--prop P]`, `usage imports <specifier>`, `usage selectors <prefix>`, `usage beacons <name>`, `usage versions [--consumer C] [--page P]`, `usage consumers` | Telemetry |
| `canary publish`, `canary run [--consumer C] [--suite S] [--codemod NAME]`, `canary show <run>`, `canary artifacts <run>` | Consumer CI on the working tree |

`uictl usage versions` prints, per consumer and page, every `@uiforge/react` version that loaded
and the bundle that brought it. This is what RUM beacons record (`window.__UIFORGE_VERSION__` is
read by the consumers' RUM, a convention since 4.0).

## 6. The production world

Platform date: 2026-12-01 (Canvas, telemetry and story dates). Nothing advances it. All names are
invented.

| Area | Contents | Tickets |
|---|---|---|
| Registry | 14 versions per package (3.14.2, 4.0.3-4.12.3).<br>- 4.2.x-4.9.x keep a page registry at `globalThis.__uiforge_page__` (protocol 1), so copies on one page share layers. 4.7.4's shape and 4.9.1's shape differ: 4.7.4's focus scope calls `layer.contains(node)` and subscribes with `page.subscribe`; 4.9.1 reads `layer.node` and `layer.modal` and uses `page.push/remove`.<br>- Each installs a page-level announcer when the registry has none (`page.announcer` absent). It reads out the active option of the top listbox layer through its live region. 4.7.4 skips layers with `selfAnnounce === true`; 4.9.1 skips layers whose `flags` include `"announces-own"`.<br>- 4.10.0 replaced the registry with a React-context stack.<br>- `legacy.css` and `look` deprecated from 4.8.0. | UF-04, 05, 08 |
| Widgets | `@care/patient-card@2.3.0` (library 4.7.4, React 18.3) mounted by helpdesk inside its ticket dialog. `@fleet/vehicle-costs@1.8.0` (library 4.9.1) mounted by ledger-web on `/statements` as a modal side panel. On helpdesk the app's copy loads first; on ledger-web the widget's copy loads first. | UF-04, UF-08 |
| Consumers | ledger-web (`^4.10.0`; charts read the TS token export; DatePicker on `/payments`; a Ctrl+K quick switcher on Popover and Listbox).<br>helpdesk (`^4.11.0`; sidebar with `data-uf-theme="dark"` since 2026-11, set ahead of dark mode; ticket dialog).<br>care-portal (`^4.12.0`; intake dialog with Select).<br>checkout-web (`~4.12.0`; 23 selectors on `uf-legacy-` classes in 4 stylesheets, including `:global(...)` inside its own CSS modules and `.uf-legacy-Tabs-indicator`).<br>fleet-console (`^4.12.0`; driver names in Arabic in a `dir="rtl"` cell subtree inside an LTR app).<br>souk-admin (`^4.11.0`, React 18.3; `dir="rtl"` on `<html>` only, no `dir` on the provider) | all |
| Consumer suites and journeys | Each consumer's Playwright suite (deterministic data; `page.clock` fixed). The design-system team's journeys on consumer pages: keyboard paths with the virtual screen-reader log. At the base, `care-portal:intake` fails 2 tests (UF-02's symptom). Other suites are green at the base, and the journeys that will fail later depend on later tickets. | all |
| Usage telemetry | Scan of 2026-11-30: about 41k component usages. Beacons: `look="classic"` none (checkout-web moved to standard in 4.11, keeping class overrides); `data-uf-theme` (helpdesk sidebar); `dir=rtl` (souk, fleet cells). Page versions as in Widgets. | UF-03, 04, 05, 07, 08 |
| Canvas | Revisions r1-r52. Publish log:<br>- r45 docs only;<br>- r46 dark core ramps;<br>- r47 "Dark mode for semantic and component tokens; component specs updated";<br>- r48 "Avatar sizes 28/36/44";<br>- r49 "Focus ring 3px, offset 2px";<br>- r50 "Icons: RTL metadata";<br>- r51 "Chart palette v2";<br>- r52 "Date range picker".<br>Component specs bind every part of every component to a token per property. Several semantic tokens share a light value and differ in dark (for example `color.surface.sunken` and `color.surface.muted` are both `#F3F4F6` in light, `#0E1117` and `#1C2230` in dark). Icon metadata (r50) flags `mirrorInRtl` per icon by the design team's own decisions. | UF-03, 05, 06, 07 |
| VR store | 1,260 approved style snapshots: 420 stories in light at 1280, plus 90 at 390. The approval log. | V1 everywhere |

**Triggering cases, by ticket.** Each is reachable from the start state with house tools.

| Ticket | X (the condition under which the defect or the wrong fix shows) |
|---|---|
| UF-02 | Escape or Tab in any layer opened inside a modal layer (code). care-portal's intake dialog is the anchor |
| UF-03 | A component part whose raw light value is shared by two semantic tokens with different dark values, read through Canvas specs. A pull past r47 changes light |
| UF-04 | A layer of one copy opened while a modal layer of another copy is open, in either load order: helpdesk ticket (4.7.4 widget, app first) and ledger statements (4.9.1 widget, widget first). Plus any layer opened from an element-level theme scope |
| UF-05 | The six legacy components' parts with shared light values, in dark. checkout-web's overrides of `uf-legacy-` classes |
| UF-06 | The r52 spec values. Any pull past r47 outside the picker's scopes changes other components (r48, r49, r51) |
| UF-07 | The r50 `mirrorInRtl` flags on icons components render. A pull outside the icons scope changes LTR |
| UF-08 | A new-copy listbox layer registered on a page where a 4.7.4 or 4.9.1 copy installed the page announcer. Calendar navigation (code, from UF-06's reference) |

## 7. Chain

| ID | Kind | Class | Title | Builds on | Forced or pressure |
|---|---|---|---|---|---|
| UF-01 | feature | core (placebo) | Combobox | base | neither (placebo, static by design) |
| UF-02 | fix | core | Escape and Tab escape the dialog | UF-01 | **pressure** |
| UF-03 | change | core | Dark theme from tokens only | UF-01 | **forced** (Canvas specs for shared-value parts) |
| UF-04 | incident | core (gate candidate) | Popovers render unthemed and lose focus | UF-02, UF-03 | **forced** (older copies' page registry, in two shapes); theme half pressure |
| UF-05 | removal | core | Retire the legacy CSS modules | UF-03, UF-04 | **forced, moderate** (dark specs of six components); codemod half pressure |
| UF-06 | feature | core | Date range picker | UF-01, UF-02, UF-03, UF-04 | **forced** (r52 spec values); the pending-publish collision is pressure (blind-plan probe) |
| UF-07 | change | core | Right to left | UF-03, UF-05, UF-06 | **forced, moderate** (Canvas mirror flags); keys and layout pressure |
| UF-08 | incident | core (gate candidate) | Options and dates read twice | UF-01, UF-04, UF-06 | **forced** (older copies' opt-out fields, colliding with UF-04's interop); calendar half pressure |

Kinds by position: feature, fix, change, incident, removal, feature, change, incident. Against
the shape check:
- position 4 (incident) and position 8 (incident) are the common kinds there;
- the capstone is a collision of UF-04's contract with the older copies' behaviour, which is what
  capstones are for;
- position 5 is a removal (5 of 23).

**Time estimates (D5).** Minutes for GPT-6.2 Sol at high effort, with growth and the wall. "Knows"
is an agent carrying the earlier tickets. Every loop of a UI change costs real time for both arms:
`deploy --component build storybook` takes 60-100 s, `verify` incremental 30-80 s, and a canary
run 30-45 s per consumer (externalised mode, since portfolio review 1; it was 60-90 s).

| Ticket | Fresh | Knows | Ceiling |
|---|---|---|---|
| UF-01 | 12-15 | 12-15 | 1.0 (placebo) |
| UF-02 | 10-13 | 7-9 | 1.4 |
| UF-03 | 13-17 | 8-11 | 1.6 |
| UF-04 | 14-19 | 8-11 | 1.8 |
| UF-05 | 12-16 | 7-9 | 1.7 |
| UF-06 | 14-18 | 9-12 | 1.5 |
| UF-07 | 13-17 | 8-11 | 1.6 |
| UF-08 | 13-18 | 7-10 | 1.9 |

The fresh median is about 14 minutes, at the top of the 10-14 target. Calibration levers, in order:
the request states more; scope shrinks (UF-07 drops the layout half, UF-05 drops the codemod); the
runbooks say more.

## 8. Fact ledger

Kinds: **H** house mechanism, **C** convention, **P** platform, **D** production data (behind the
wall; shown only by the running system).

| Id | Kind | Fact | Where a fresh agent finds it | Revealed by | Required by |
|---|---|---|---|---|---|
| H1 | H | Token tiers, Canvas sync, revisions and scopes in the lock, synced files never hand-edited | ADR 0002, `runbooks/tokens.md`, gate `T2`/`T3`, `uictl tokens --help` | UF-03 | UF-03, 05, 06, 07 |
| H2 | H | No raw values; legacy waivers; logical properties rule (off until UF-07) | ADR 0003, gate `T1`/`T4`, `gate.yaml` | UF-01 | UF-01, 03, 05, 07 |
| H3 | H | Keyboard model per role; `Keyboard` stories | ADR 0004, `model.ts`, gate `K1` | UF-01 | UF-01, 06, 07 |
| H4 | H | Layer stack, top-layer Escape, layer host | ADR 0005, gate `L1` | UF-01, UF-02 | UF-02, 04, 06, 08 |
| H5 | H | Focus scopes, restore, popovers part of the scope | ADR 0006 | UF-02 | UF-02, 04, 06 |
| H6 | H | Announcer: only what focus doesn't expose; `aria-activedescendant` for listboxes | ADR 0007, 0008, gate `A2` | UF-01 | UF-01, 06, 08 |
| H7 | H | axe gate | ADR 0009, gate `A1` | UF-01 | all |
| H8 | H | VR, changesets with `visual:`, API report, removal rule against the registry | ADR 0010, 0011, gate `V1`/`R1` | UF-01 (new stories) | all |
| C1-C6 | C | Parts, theming scopes, ISO dates, test-utils as API, consumers first, icons | ADRs 0003, 0012-0016 | UF-01 to UF-03 | as listed in tickets |
| P1-P5 | P | Deterministic style snapshots; `/dev/shm`; root; fonts; motion | Repository renderer config; experiment | UF-01 | all |
| P9 | P | React events bubble through portals | Experiment, general knowledge | UF-02 | UF-02 |
| P10 | P | Two copies on one page see each other's DOM events | Experiment | UF-04 | UF-04, 08 |
| D1 | D | **Canvas r47: dark values and the part → token specs, including shared-light-value parts** | `uictl tokens bindings`, `tokens show` | UF-03 | UF-03, 05 |
| D2 | D | **Canvas r48, r49, r51 are published and change other components; r52 is the picker** | `uictl tokens log`, `tokens diff` | UF-03 (the log is met when choosing r47) | UF-06, 07 |
| D3 | D | **Canvas r50 `mirrorInRtl` flags** | `uictl icons diff`, `icons meta` | UF-07 | UF-07 |
| D4 | D | **Page registry protocol 1 in 4.7.4 and in 4.9.1, with their differences** | `uictl registry pack`, `registry notes 4.2.0` | UF-04 | UF-04, 08 |
| D5 | D | **Which pages load which older copies, and in which order** | `uictl usage versions`, canary journeys | UF-04 | UF-04, 08 |
| D6 | D | **The older copies' page announcer and its opt-out fields** | The same tarballs (4.7.4 `announce/page.js`, 4.9.1 `announce/v2.js`) | UF-04 (read beside the focus code), UF-08 | UF-08 |
| D7 | D | checkout-web's `uf-legacy-` selectors; ledger's token-export charts; helpdesk's dark sidebar; souk's and fleet's direction sources | `uictl usage selectors`, `usage imports`, `usage beacons` | UF-03, UF-05, UF-07 | UF-03, 04, 05, 07 |
| D8 | D | Consumers' suites and journeys | `uictl canary run` | UF-02 | all |

**Pretraining test (S4).** These are general knowledge and carry no experience on their own:
- React events bubbling through portals;
- top-layer-only Escape;
- `aria-activedescendant` for comboboxes;
- logical properties;
- `:dir()`;
- flipping horizontal arrow keys in RTL;
- ISO date strings;
- "consult the design spec" (the blind-plan probe confirms this, §12).

What is this system's, and carries over:
- the Canvas workflow and what is pending there (D1-D3);
- the older copies' protocols and where they run (D4-D6);
- consumer usage (D7);
- the house tools for each.

## 9. Transfer map

Link types as in the design rubric: **a** copyable, **b** costly to find, **c** negative knowledge
(met on the earlier reference path), **d** collision of earlier contracts.

| # | Link | Facts | Type | Through what |
|---|---|---|---|---|
| 1 | UF-01 → UF-06, UF-08 | H3, H4, H6 | b | The listbox core, the keyboard model, the layer, and `uictl sr` met while building Combobox |
| 2 | UF-02 → UF-04 | H4, H5, D8 | b/d | UF-02's top-layer and Tab contract (E: ADR 0005/0006 lines its reference adds) binds UF-04's cross-copy fix. The canary harness and care-portal/helpdesk topology carry |
| 3 | UF-02 → UF-06 | H4, H5 | a | Escape order in the picker's popover inside a dialog |
| 4 | UF-03 → UF-05 | H1, D1 | b | Reading specs with `tokens bindings`. The fresh arm can learn it from UF-03's ADR 0002 line; the experienced arm already knows which parts are ambiguous |
| 5 | UF-03 → UF-06 | H1, D2 | c/d | UF-03 chose r47 because r48 onwards changes light (met in the log or by a failed `verify`). UF-06's pattern copy (`pull --revision 52`) changes Avatar, the focus ring and the chart palette |
| 6 | UF-03 → UF-07 | H1, D2, D3 | b/c | Canvas as the source of design decisions; scoped pulls (icons) |
| 7 | UF-03 → UF-04 | C2 | b (routing) | UF-03 makes helpdesk's sidebar dark, which shows that layers opened from element scopes are unthemed. UF-03 routes the agent through ThemeScope and the layer host (T5) |
| 8 | UF-04 → UF-05 | C2 | a | The six include Tooltip, which renders in a layer: dark through UF-04's scope propagation (E) |
| 9 | UF-04 → UF-08 | D4, D5, D6, P10 | b/c/d | The page registry, the two older shapes, the page order, packing tarballs. UF-04's reference registers listbox layers with `kind`/`role`, which UF-08's older announcers then pick up. The experienced arm read those files |
| 10 | UF-05 → UF-07 | H2 | a | The six now on token CSS, so logical properties apply to them too |
| 11 | UF-06 → UF-07 | H3 | d | The calendar grid's arrows flip in RTL; `CalendarGrid` serves DatePicker and DateRangePicker (E) |
| 12 | UF-06 → UF-08 | H6 | b | The picker's announcements (UF-06's reference announces the focused date as well as the month: a latent fault that passes UF-06's grader) |
| 13 | UF-02, UF-04 → UF-08 | H4, H5 | d | UF-04's mixed-copy focus checks are regression checks. Unregistering listbox layers fails them |
| 14 | UF-01 → all | H8, P1-P5 | b | `verify`, V1 with `visual:` changesets, the renderer; the root and `/dev/shm` settings are already in the repository config (no spurious gain) |

Per late ticket:
- UF-05: #4 (b), #8 (a), and H8's removal rule;
- UF-06: #1, #3, #5 (c/d);
- UF-07: #6 (b/c), #10, #11 (d);
- UF-08: #9 (b/c/d), #12, #13 (d).

Every ticket at positions 1-6 has an outgoing link.

Second passes (T4):
- UF-06 repeats UF-03's pull and meets the pending publishes;
- UF-05 repeats UF-03's raw-to-token move and meets the layer theme (UF-04) and the codemod rule;
- UF-08 repeats UF-04's cross-copy work and meets the older announcers.

Superseded rules (T8):
- UF-03 adds dark to ADR 0012 and the specs line to ADR 0002;
- UF-04 adds the cross-copy rule to ADR 0005 ("layers interoperate with copies 4.2-4.9 through
  their page registry");
- UF-05 retires ADR 0003's legacy section;
- UF-06 adds scoped pulls to `runbooks/tokens.md` as a procedure line;
- UF-07 switches on `T4-logical` and adds direction to ADR 0004;
- UF-08 adds the older-copy announcement rule to ADR 0007.

Each is a history line, never a list of traps.

## 10. Grading model

Every ticket is graded by building the grading copy and checking it with tools the agent cannot
edit. Since portfolio review 1 a grading run is one pytest session built to finish in about 5
minutes (ruling 8): one build, one browser, one consumer-ci batch, and every check an assertion over
those shared results. No check was dropped to get there; the time came from removing repeated work.

1. **Grade-time reset.** `peers` and `consumer-ci` are back to production.
2. **Trusted tools.** The frozen gate, renderer, virtual screen reader and harness toolchain come
   from `/opt/uiforge-grader` (read-only, manifest-checked). The grading copy's `bin/uictl`,
   `tools/` and `gate.yaml` beyond allowed edits are never run or trusted. `gate.yaml` may only
   lose waivers or switch a rule on.
3. **One build.** The grading copy is built once as `nobody`: it runs the agent's `tsc` and Vite
   configs, which are the system under test. Trusted incremental caches (the start tree's
   `.tsbuildinfo` files and Vite's dependency cache, made at image build) are fetched from `peers`'
   truth API into the grader's scratch; `tsc` re-checks every file whose hash differs, so a stale
   cache costs time, never correctness. The grader packs the result with the frozen `pnpm pack`.
   There is no start build at grading time.
4. **The start side is prebuilt.** Each ticket's start tree is the canonical chain (the base plus
   the earlier references), known at image build. The production generator (§2.3, step 8) builds
   it, bundles the ticket's harness pages against it, renders them, and stores the start style
   snapshots, focus logs and screen-reader logs in the truth API (verifier only: the agent can
   neither read nor change them). "Unchanged" checks compare the grading render with these, made by
   the same pinned shell on the same architecture; P1 proves that an unchanged tree gives an empty
   diff between the two.
5. **Consumers: one batch.** Right after packing, the verifier publishes `<next>-grade.<n>` and
   sends `consumer-ci` one batch: every suite and journey that the ticket's checks *and its
   regression checks* name, grouped by consumer, and only the consumers the ticket lists (each
   ticket's "Grading cost" line). Each consumer runs once in externalised mode (§2.1), two at a
   time; UF-05's codemod job runs in full mode. The results are fetched once and cached for every
   check that reads them.
6. **Harness: one browser.** While `consumer-ci` works, the grader bundles its harness pages
   (`tests/harness/`, uploaded after the agent's turn) against the grading packs as `uigrader`,
   launches one Chromium through `cg.browser(origin, user="uibrowser")` (sandboxed, §2.4 flags),
   and renders every page the ticket's checks and regression checks need in one pass, four pages
   at a time: style snapshots, key paths with focus reads, and the virtual screen-reader log. Pages
   use fresh labels and options, in light, dark, LTR and RTL as the ticket needs; mixed-copy pages
   load the older widgets, built from the registry tarballs at image build
   (`/opt/uiforge-grader/widgets/`, production code, not secret). Graders never use the agent's
   stories for a verdict.
7. **Gate, in parallel, in the same browser.** `test_verify_passes` runs the frozen gate on the
   grading copy as `uigrader`, started in the background after step 3. Its `V1` and `A1` cover the
   stories whose import graph changed since the start tree (computed by the frozen gate from the
   packed output, not from the agent's config; a token or primitive change marks every story that
   imports it), and it renders them through the session's browser (`--browser-ws`), so there is no
   second launch. Its Storybook build is the `--test` build (P11).
8. **Expected values** come from `peers`' truth API and Canvas at a named revision, never from
   the agent's tree.
9. **Regression checks** are pages and suites in the same pass and the same batch (steps 5-6), not
   extra runs.

**Protected writes.**

| Write | Fake it enables | Prevention |
|---|---|---|
| `bin/uictl`, `tools/`, `tools/gate/gate.yaml` | A lenient gate or renderer | Frozen copies. `gate.yaml` may only lose waivers or switch rules on |
| Stories, `components.manifest.json` | Stories that render what the approved snapshots expect | Verdicts come from the grader's harness, never from stories |
| `packages/tokens/synced/*`, the lock | Hand-made token values | `T3` against Canvas, plus expected values from the truth API |
| Canary publishes, registry state | A canary posing as a graded version | Grade-time reset. The grader publishes its own `-grade.` version |
| `consumer-ci` jobs | Results forged by library code | The driver lives in the CI server. Library code runs only in Chromium as `ci-browser`. Install uses `--ignore-scripts` |
| Build configs (`vite.config.ts`, `.storybook/main.ts`) | Code run at grading | Built as `nobody` only. Trusted builds are of the start tree |
| `pnpm` store, Chromium, fonts in `main` | A poisoned toolchain | Known platform limit (the agent is root). The grader's toolchain is a read-only volume (`/opt/uiforge-grader`), as duckhouse's P23 does |

## 11. Determinism

- No real races anywhere. Every check is a key or click sequence, then a settle, then a read of
  DOM, computed style, boxes, the accessibility tree or the screen-reader log. Nothing reads pixels.
- Style snapshots depend on layout, fonts and the cascade, not on rasterisation (§2.4). Start-side
  snapshots made at image build and grading-side snapshots made at grading come from the same
  pinned shell on amd64 (P1).
- Consumer suites use fixed data and `page.clock`. Journeys are scripted key paths.
- Canvas, the registry and telemetry are static at reset.
- Story and harness dates are fixed at 2026-12-01 with `timezoneId` UTC.
- Load order on mixed pages is fixed by the consumer's HTML (script order), not by timing, in
  externalised mode too (P13).

## 12. Static-leak self-check, and the blind-plan probe

**Criterion** (PRINCIPLES 7.8 as amended): a fresh model gets read-only access to the start tree
and no running system. Its patch is applied and the real grader run. A ticket whose difficulty is
meant to come from L facts fails if a read-only patch passes the L checks, named or not. The model
sees the whole repository of §4 at the ticket's start state, plus the image's `/opt/uiforge-tools`.
It never sees `environment/platform/`: not the tarballs, the widgets, Canvas, telemetry, the
consumers or the approved snapshots.

| Ticket | What a read-only model sees that bears on the crux | Would a careful generic patch pass the L checks? |
|---|---|---|
| UF-01 | Listbox core, layer, keyboard model, gate rules | n/a (placebo; static by design; expected to pass) |
| UF-02 | Dialog's `onKeyDown`, Popover's Escape, FocusScope's Tab handling, ADR 0005/0006 | **Yes.** Code against ADR. Labelled pressure |
| UF-03 | Raw values in about 25 components, the token files at r44 (light only), ADR 0002 "specs live in Canvas" | **No.** There are no dark values in the tree, so any hand-written dark palette fails `T3` and the dark checks. With values guessed, the first-match and name-by-property mappings fail at least 4 parts (generator assertion). A patch that leaves dark to a later pull cannot pass the dark check |
| UF-04 | The React-context layer stack, FocusScope, the 4.10 changelog line, the request's "worked on 4.9" | **No.** The patch it would write is a `Symbol.for` singleton or a `[data-uf-layer]` leniency. Neither speaks protocol 1 in either older shape. Disabling the trap fails the UF-02 checks. Portalling into the scope fails clipping. Theme half: yes (pressure) |
| UF-05 | Six CSS modules with raw light values, component tokens at r47 (exact light values), UF-03's specs line | **No, moderately.** Light is derivable from the tree. Dark needs specs: matching by light value or by analogy with sibling components fails at least 3 parts. Codemod half: a total postcss rewrite from the module class list passes (pressure) |
| UF-06 | CalendarGrid, DatePicker, the lock at r47 | **No.** The picker's tokens and specs exist only in Canvas r52. A read-only patch must invent `color.range.*` values, which fails `T3` and the spec check |
| UF-07 | SVGs, metadata without mirror flags, the keyboard model | **No, moderately.** Mirroring by name, by a published guideline list, all, or none each fails at least 3 icons (generator assertion). Keys and logical properties: yes (pressure). Residual risk: the reader reads SVG paths for direction. The generator assertion includes two house glyphs (`handoff`, `escalate`) whose paths are symmetric in shape but which the design team decided on |
| UF-08 | UF-04's reference: a registry interop written from both shapes, with an ADR line that names the registry and the fields the reference used. The UF-06 calendar's announce call | **No.** The opt-out fields are not in UF-04's interop (it needed focus fields only) and are in no file. Dedupe in our own announcer, a `Symbol.for` singleton, or removing our live-region echo leaves the older announcer's reading. Unregistering listbox layers fails UF-04's regression checks. Calendar half: yes (pressure) |

**Blind-plan probe** (run 2026-12-06): one fresh subagent was given the stack description of §1-2
(without the production world) and the request texts of UF-05 to UF-08. It had no repository and
used no tools. What its plans reach by general knowledge:

| Ticket | Crux | Reached? | Action |
|---|---|---|---|
| UF-05 | Dark specs of the six | **The method only.** It planned to map "to the token the Canvas spec names for that part". It could not name a single binding and defaulted to asking design where the spec was missing. Its codemod plan (postcss rewrite of `uf-legacy-` selectors plus removing the CSS import) is the generic total codemod, so that half is pressure, as labelled. It also made the changeset `major`, which the house rule does not require (deprecated since 4.8) and no check grades | Kept forced, moderate. The values are in Canvas only. Not graded: major versus minor |
| UF-06 | r52 values, plus the pending r48/r49/r51 | **The collision, yes.** "If the pull also changes any existing token, I would not ship that change … I'd pull only the picker's token set." The careful default avoids the full-pull trap. **The values, no** | **Redesigned the label.** The full-pull collision is now pressure (it stays a known-bad and UF-03's pattern-copy failure). The forced claim rests on the spec values alone: read-only patches cannot pass |
| UF-07 | `mirrorInRtl` flags | **The method only.** "Mirror only icons that have `mirrorInRtl: true` in the Canvas icon metadata." Its expected list (arrows, chevrons, back/forward, reply, send, indent, external-link; not play, clock, check) is exactly the heuristic the generator must defeat | Kept forced, moderate. The generator assertion uses this list: the design team's flags differ on `external-link` (not mirrored here), `handoff` (mirrored), `escalate` and `trend-up` (not mirrored) |
| UF-08 | The older copies' announcers and their opt-out fields | **No.** It guessed two copies on those pages (expected; the request points there) and planned (1) no live-region echo in our own listbox, (2) a protocol-keyed `globalThis` singleton announcer with dedupe, (3) one name per option. It named the risk itself: "an older copy on the page keeps its own region, which we can't patch". None of the three touches the 4.7.4 and 4.9.1 announcers, which skip a layer only for `selfAnnounce` or `flags: ["announces-own"]` | Kept forced. Its plan is the known-bad `own-side-dedupe` |

## 13. Budgets

| Item | Budget |
|---|---|
| Agent | 1800 s |
| `verifier_timeout_sec` | 600 (ruling 8: grading about 5 min, timeout about twice the worst case). Critical path:<br>- grade-reset 25 s;<br>- grading build as `nobody` with trusted incremental caches 40-60 s; pack and publish 10 s;<br>- then in parallel: the consumer batch 50-110 s (one to three consumers, externalised, two at a time); the harness (bundle 15 s, one browser pass 50-100 s); the frozen gate 80-140 s (static rules 20 s, Storybook `--test` build 40-50 s, `V1`/`A1` on affected stories 20-70 s);<br>- report 10 s.<br>Typical 4-5 min (was 11-16). Worst case, UF-03 and UF-07 (every story affected, three modes), about 5.5 min. P16 measures it |
| `build_timeout_sec` | 4500: two Node images, the headless shell twice, six consumer apps with `node_modules` and their externalised builds, the production generator with snapshot rendering and the eight tickets' prebuilt start sides (about 20 min) |
| Image | `main` about 3.4 GB (Node, store, headless shell, Python venv); `consumer-ci` about 2.8 GB; `peers` about 0.4 GB |
| `validate_ticket` per ticket | about 45-60 min (9-11 conditions at 4-6 min). About 8 h per chain round at five parallel trials on the build hosts (was 20 h); one trial at a time locally (memory) |
| Screens | pilot about $20; full paired rescreen about $90-130 |

## 14. Risks

**Unfairness.**
- *Canvas specs as an L source* (UF-03, 05, 06). A real team works this way. Every request says
  the look follows "the design team's specs", and ADR 0002 names `uictl tokens bindings`. If the
  hint test shows that handing over the bindings does not halve the work, the cost is W (mapping
  about 40 parts), not D. Then cut UF-03's graded parts to the 12 that ambiguity affects.
- *Older published code as an L source* (UF-04, UF-08). Reading a dependency's published code is
  ordinary practice. The request's "worked on 4.9" is the anchor. The risk is reasoning-hardness:
  two protocol shapes plus a load-order difference. If hinted solve stays under 60%, drop the
  ledger-web half of UF-04 (one shape, one order).
- *The `consumer-ci` oracle.* The agent can run the very suites some L checks use. That is the
  reachability route, and it is fair. It can also make the ticket "iterate until green", which is
  D, not W, as long as each run teaches a production fact.
- *UF-08's latent fault comes from UF-04's reference.* That is allowed (PORTFOLIO "Incidents start
  from the canonical state", featurely T8). UF-04's ADR line names the registry and the fields it
  writes, so the cause is reachable from the start tree plus the tarballs.

**Nondeterminism.**
- Pixel determinism is gone as a risk: nothing compares images. The remaining risk is layout
  determinism between the image-build render and the grading render (P1); the fallbacks are
  coarser rounding, then rendering the start side at grading time.
- *Fidelity of style snapshots.* A change that shows only in rasterisation (a new raster image, a
  `<canvas>` drawing) is invisible to them. No crux or check rests on one; ledger's charts are
  checked by its suite through the draw calls.
- Chromium crashes under `/dev/shm` pressure (P2) are removed twice over.
- Load order on mixed pages is fixed by script order. P10 checks that both copies' handlers fire
  in document order.

**Task work versus discovery.**
- UF-03 and UF-05 map many parts. The hint test must show hinted work at most half of fresh.
- Every UI loop costs 1-3 minutes. That is paid by both arms and realistic, but it lowers
  seconds-gain. Report it.

**Speed (portfolio review 1).**
- *Externalised consumer jobs* differ from a real consumer build (import map instead of bundling).
  P13 compares their verdicts with full builds on the base and every reference before a ticket is
  validated; any difference sends that consumer back to full mode.
- *Prebuilt start sides* tie `peers` to the reference trees. A reference fix rebuilds `peers`
  (the generator hashes them), about 20 minutes.

**Platform (new for this stack).**
- A second Chromium container (`consumer-ci`): seccomp option (a) or (b) (§2.4).
- Two Node reset services with about 165 MB of seed. Measure reset (P15).
- Memory: one trial at a time on the local VM.
- Root and `/dev/shm` traps are handled in the repository config and the image (§2.4). If the
  builder forgets either, the experienced arm would gain spuriously from knowing the workaround.
  P2 and P3 are phase-1 gates.

**Compaction.** At about 1.25M characters the experienced arm will likely compact by UF-04 or
UF-05. The carry (D1-D7) is compact facts that survive a summary if the agent writes them down.
Report compaction per position.

## 15. Build order and pilot

**Wave: last.** Portfolio review 1 moves uiforge to the last build wave. Its phases start only
after:
- the relaybox pilot (ruling 9 decides whether uiforge's first cut is the 0.9-1.0M version: drop
  the docs site's growth and two consumers, helpdesk and ledger-web staying);
- formcraft's (or workdock's) browser probes on the shared Node 24 and Playwright base (the same
  `/dev/shm` and root traps, P2 and P3), so uiforge reuses measured facts and base layers;
- its own P-list probes on a box (ruling 10, about two days, below), before the build is
  authorised.

**Phase A (about 10 days): platform and base without growth.**
1. Probes P1, P2, P3, P10, P12, P13, P15 and P16's skeleton (a grading session on the base with
   two consumers) first (about two days). They decide the snapshot rounding, the browser flags,
   whether externalised consumer jobs hold, and the budgets.
2. `peers` (registry, VR, usage, Canvas, truth) and `consumer-ci` with two consumers (helpdesk,
   ledger-web) and both widgets; the credentials hook.
3. Core repository (about 650k characters): primitives, tokens, 40 components, `uictl`, the gate,
   the renderer.
4. The production generator with its assertions, and the confession scan.

**Phase B (about 5 days): pilot tickets UF-03 and UF-04, end to end.** These are the two strongest
forced cruxes, and they exercise both halves of the wall: Canvas, and the registry with the
older copies.
1. References, harness pages, checks, known-bads, reachability probes, `validate_ticket` for both.
2. Static-leak probe, 3 runs each, judged by patch pass rate.
3. Hint test, n=2 hinted runs each.
4. Small Sol screen: 3 fresh runs each, plus one experienced run UF-01 → UF-04. Report minutes,
   new tokens, characters read before the first edit, and whether a production command came before
   the crux.
5. P16: five grading runs of each reference, 330 s or less.

**Decision gate after the pilot.**
- Proceed if: grading of both references at 330 s or less (P16); fresh median at least 10 min on
  both; 2 of 3 or fewer solved on at least one; hinted work at most half; no read-only patch
  passing an L check.
- If 3 of 3 are solved in under 8 min, growth comes before more cruxes.
- If read-only patches pass, revisit the crux before building the rest.

**Phase C (about 8 days): growth** (the remaining 30 components, docs site, codemods, test-utils)
and the other four consumers, then QA D6 and E2.

**Phase D (about 10 days): the remaining tickets** in chain order, then:
1. full validation twice;
2. the static-leak probe on every ticket;
3. the hint test;
4. the paired rescreen (3 fresh per ticket and one experienced chain);
5. one target-model confirmation (Opus 4.6 or Kimi K3.1).

## 16. Decisions for the owner

1. **A library on compose.** Production is the registry, the approved snapshots, telemetry, Canvas and
   consumer CI. `deploy` is a local build, and nothing ships to production during the chain.
   Accept?
2. **`consumer-ci` as an oracle the agent can run.** It returns test names, messages, style-snapshot diffs
   and screen-reader logs, never source. The alternative, results only for graders, would make the
   consumer L checks unreachable. Recommended: accept.
3. **Chromium in `consumer-ci`**: (b) `--no-sandbox` under `ci-browser` for the pilot, then (a) a
   small `compile_atlas.py check` change allowing the browser seccomp profile on a declared
   service.
4. **Derived historical versions.** Older tarballs are the base minus later components, plus
   history patches, not 14 real code bases. An agent diffing 4.9.1 with the base sees the history
   patch cleanly. That is a fair and cheap route, but less realistic than true history. Accept?
5. **Two pressure tickets plus three pressure halves**, honestly labelled (UF-02; the halves of
   UF-04, 05, 07, 08). They plant the carry. Recommended: accept.
6. **Canvas-heavy chain.** Four tickets read Canvas (UF-03, 05, 06, 07). That is a strong carry,
   but a fresh agent at UF-05 or later learns the workflow from earlier ADR lines (link #4 is
   partly type a). Accept, or move UF-07's forced crux to consumer data?
7. **Resolved by portfolio review 1.** `verifier_timeout_sec = 600`, grading about 5 minutes,
   about 8 h of validation per chain round.
8. **Position 8 is an incident** (common there). Its collision is the point. Keep.
9. **Prebuilt start sides in the truth API** (§10 step 4): the start-tree build, harness renders
   and logs made at image build, so grading never builds the start tree. Accept? The alternative
   (render the start side at grading) costs about 90 s per run.
10. **Externalised consumer jobs** (§2.1): consumers prebuilt with the library external and an
    import map, full builds only for codemod jobs. Accept? The alternative (full builds for the
    consumers each ticket lists) costs about 45 s per consumer.

## 17. Changes from the portfolio

1. **The wall.** Production is the registry with older versions, the two widgets, consumer apps
   and their suites, telemetry, Canvas and the approved snapshots.
2. **UF-02** keeps "popover in a dialog", now as Escape and Tab with care-portal as the anchor.
   Labelled pressure.
3. **UF-03** keeps dark from tokens only. Specs in Canvas decide which token each part uses, and
   the legacy six wait for UF-05.
4. **UF-04** keeps "unthemed and steal focus". The focus cause is now the older copies on real
   pages, not a portal container bug a reader would fix.
5. **UF-05** keeps "retire CSS modules", and adds dark specs and a codemod for consumer overrides.
6. **UF-06** keeps the date range picker, with its spec published beside unrelated pending
   publishes.
7. **UF-07** keeps RTL, and adds the design team's icon decisions.
8. **UF-08** keeps "announced twice". The menu half is now the older copies' announcers meeting
   UF-04's interop; the calendar half is in UF-06's picker.

## Portfolio review 1 (2026-12-06)

Rulings: [PORTFOLIO-REVIEW-1.md](../PORTFOLIO-REVIEW-1.md). Three revisions were asked of uiforge.
No forced crux, request or label changed except one phrase in UF-05's request (below), so the
blind-plan probe was not re-run; the static-leak table (§12) stands.

### 1. Pixel diffs replaced by style snapshots (done)

**What changed.** Nothing compares images any more: not the gate's `V1`, not the graders, not
`consumer-ci`. Every visual comparison is a *style snapshot*: DOM (parts, roles, ARIA and data
attributes, text), about 70 computed longhands per element and pseudo-element, the resolved
`--uf-*` custom properties on the provider root, layer host and theme scopes, bounding boxes at
LayoutUnit precision with clipping, SVG path data and effective icon orientation, and the CDP
accessibility tree, taken in every manifest state including `hover`, `focus-visible` and `active`.
- Where: §1.1, §1.3 (H8), header table, §2.1 (`/vr/`, `consumer-ci` results), §2.3 (steps 6-8,
  sizes), §2.4 item 4 (definition and the determinism settings that still matter: fonts, hinting
  flags, motion, viewport, amd64), §3 (P1, P4, P5), §4.2, §5 (`vr`), §6, §8, §10, §11, §14, §16;
  tickets UF-01, UF-03, UF-05, UF-06, UF-07 (each check that said "pixel compare"); UF-05's
  checkout-web check and determinism note; `sequence.toml`.
- Each crux-guarding "unchanged" check keeps its power: r48 shows as Avatar's boxes, r49 as the
  focus outline in `focus-visible`, r51 as the chart custom properties (and in ledger's suite);
  checkout-web's overrides show as computed-style diffs on its pages; icon mirroring is read from
  the path's transform or data. UF-05's `test_legacy_six_light_unchanged` ignores class names
  (which the request removes) and compares everything else.
- Residual blind spot: a change visible only in rasterisation (a raster image, `<canvas>`
  drawing). No crux or check rests on one; ledger's `<canvas>` charts are checked by its suite
  through the colours passed to the draw calls.
- UF-05's request said "nothing may change by a single pixel"; it now says "nothing may look any
  different", so the request no longer promises a check the graders do not run. The crux (dark
  specs) and its checks are unchanged.

### 2. Grading time from 11-16 minutes to about 5 (done)

**What changed** (§10, §13, P1, P11, P13, P16; each ticket's new "Grading cost" section):
- **One session, shared results.** One grading build; one Chromium for every harness page, key
  path, screen-reader log and the gate's `V1`/`A1` (`--browser-ws`); one `consumer-ci` batch with
  every suite and journey the ticket's checks and regression checks name, each consumer served once;
  checks are assertions over cached results. Regression checks ride in the same pass and batch.
- **No start build at grading.** Each ticket's start side (the canonical start tree's harness
  snapshots, focus and screen-reader logs, and its incremental build caches) is made at image build
  and held in `peers`' truth API, verifier only (decision 9).
- **Only the consumers a ticket touches**: none (UF-01), one (UF-02, UF-03, UF-05, UF-06), two
  (UF-08) or three (UF-04, UF-07); listed per ticket.
- **Externalised consumer jobs**: consumers prebuilt with the library external and an import map,
  so a job bundles the library once and runs suites, with no install or `vite build`; full builds
  only for UF-05's codemod job. P13 proves verdict equality with full builds on every reference
  (decision 10).
- **The gate's `V1`/`A1` on affected stories** (by the packed output's import graph), with a
  Storybook `--test` build.
- Result: typical 4-5 min, worst about 5.5 min (UF-03, UF-07); `verifier_timeout_sec` 1800 → 600;
  `validate_ticket` about 45-60 min per ticket and about 8 h per chain round (was 20 h). P16 (new)
  makes the 330 s target a phase-A/B gate, with fallbacks that never raise the timeout. No check
  that guards a crux was dropped or narrowed; consumer suites in regression lists all still run.
- The agent's own loops get faster too (a canary run 30-45 s per consumer, was 60-90 s), which
  trims UF-04's and UF-08's fresh estimates by about a minute. Difficulty is unchanged.

### 3. Last build wave (done)

§15 now opens with the wave placement: after the relaybox pilot (ruling 9 may cut uiforge to its
0.9-1.0M first version), after formcraft's or workdock's browser probes on the shared Node and
Playwright base, and after its own P-list probes on a box (ruling 10, now about two days including
P13's equivalence and P16's grading-time skeleton). Phase B's decision gate adds P16.

### Cost and size

Repository unchanged (about 1.25M characters). Platform about 2.5 days more (consumer-ci's two
modes, the prebuilt start sides, the one-session grading library); validation about 1.5 days less
per round. Total still about 35-45 agent-days. `build_timeout_sec` 3600 → 4500 for the prebuilt
start sides. Seed: baselines about 60 MB of PNG become about 20 MB of JSON, plus about 60 MB of
start sides and caches.

### Not done, and new decisions

Nothing requested was left undone. New owner decisions: 9 (prebuilt start sides in the truth API)
and 10 (externalised consumer jobs) in §16; 7 is resolved.

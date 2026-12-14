"""The platform a chain sequence's system runs on (docs/design/PLATFORMS.md).

compile_atlas.py builds every task the same way: one Harbor task per ordering, the same step
layout, per-step tokens, the same manifest and the same grader API (tests/run.sh, the ATLAS_*
variables, atlas_run.py, verdict.py). What depends on the platform is collected here:

    atlas     LocalStack Community behind a credential proxy and deny-guard, reset by the
              platform's controller (templates/atlas-platform/controller.py, installed as
              environment/controller/controller.py in every compiled task), shipped with
              `python3 deploy/deploy.py`. The sequence's environment/ carries the other platform
              files (proxy, deny-guard, guard, builder policy). The default, and the platform of
              every sequence built before compose.
    compose   service containers (Postgres, NATS, Redis, ...) declared in the sequence's
              docker-compose.yaml, reset by restarting them (their state lives on tmpfs) and
              shipped with the repository's own deploy entry point ([platform].deploy). The
              trusted pieces, a reset controller and main's PID-1 guard, come from
              templates/compose/odyssey-platform/ and are added to every compiled task.

Both keep one step contract: setup.sh has a trusted controller (no network, the Docker socket,
per-step tokens) reset the platform and issue a new agent identity, rebuilds the tree and
deploys it; test.sh grades with the ticket's run.sh and a grader-only identity that exists only
while the step is graded.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path

from odyssey.spec import Sequence

HERE = Path(__file__).resolve().parent
TEMPLATES = HERE / "templates"
GRADER_LIB = HERE / "grader_lib"
# The privilege drop every grader command goes through, on both platforms (PLATFORMS.md,
# "Privileges"): shipped beside atlas_grader.py and compose_grader.py in each step's tests/atlas/.
DROP_HELPER = TEMPLATES / "compose" / "odyssey_drop.py"
ODYSSEY_TEMPLATES = HERE.parents[1] / "odyssey" / "templates"


class Platform:
    kind = ""
    # How the framing header says what a reset does to the platform ("... is reset and rebuilt").
    reset_phrase = ""
    # main's PID-1 line in docker-compose.yaml; compile --unsafe-no-guard replaces it.
    guard_command = ""
    # Where the hashes of the step tokens go, relative to the task's environment/.
    tokens_file = ""
    # Where setup.sh, test.sh, solve.sh and their @@INCLUDE@@ files are looked up, in order.
    template_dirs: tuple[Path, ...] = ()
    # Whether the agent can restore the platform's services to production during its turn
    # (`odyssey-reset`, the controller's agent-reset; PLATFORMS.md, "Agent reset").
    agent_reset = False

    def base_components(self, seq: Sequence) -> set[str] | None:
        """Deploy components of the base tree; None when the platform does not list them."""
        return None

    def check(self, seq: Sequence) -> list[str]:
        """Static problems with the sequence's platform files (no Docker)."""
        return []

    def prepare_environment(self, env_dir: Path, seq: Sequence) -> None:
        """Add the platform's own files to a task's copy of the sequence's environment/."""

    def copy_grader_lib(self, dest: Path, seq: Sequence) -> None:
        """Ship the grader library (ATLAS_LIB) of every step."""
        raise NotImplementedError

    def setup_config(self, seq: Sequence) -> dict:
        """setup.sh values beyond the ones every platform gets."""
        return {}

    def test_config(self, seq: Sequence, ticket) -> dict:
        """test.sh values beyond the ones every platform gets (`ticket`: compile_atlas.AtlasTicket):
        [grading] reset_services = true has test.sh reset the services before the grader runs
        (grade-reset), and [grading].clean_start (sequence.toml) is checked after it ("Clean start")."""
        return {"ODYSSEY_GRADE_RESET": int(ticket.config.get("grading", {}).get("reset_services") is True),
                "ODYSSEY_CLEAN_START": seq.grading.clean_start}

    @staticmethod
    def grade_resets(seq: Sequence) -> int:
        """grade-resets the controller allows per step: a second one retries a failed clean start."""
        return 2 if seq.grading.clean_start else 1

    def solve_config(self, seq: Sequence) -> dict:
        """solve.sh values beyond the ones every platform gets."""
        return {}


class AtlasPlatform(Platform):
    kind = "atlas"
    reset_phrase = "the AWS environment is reset and rebuilt"
    guard_command = '    command: ["python3", "-I", "/opt/atlas/guard.py"]\n'
    tokens_file = "controller/tokens.json"
    template_dirs = (TEMPLATES, ODYSSEY_TEMPLATES)
    agent_reset = True

    CONTROLLER_DIR = "controller"            # under environment/: the controller image's files
    CONTROLLER = TEMPLATES / "atlas-platform" / "controller.py"
    # The agent's command is the compose platform's: same protocol, same token file, same ctl path.
    AGENT_RESET_CLI = TEMPLATES / "compose" / "odyssey-platform" / "odyssey-reset"
    CONFIG = "platform.json"                 # post-setup hook, deploy command, workdir (compile writes it)
    DEPLOY = "python3 deploy/deploy.py"
    # Anchors in every atlas compose file (check): the controller's tokens mount, after which compile
    # mounts platform.json, and main's ctl volume, after which it mounts odyssey-reset read-only.
    TOKENS_MOUNT = "      - ${CONTEXT_DIR}/controller/tokens.json:/etc/atlas/tokens.json:ro\n"
    CONFIG_MOUNT = "      - ${CONTEXT_DIR}/controller/platform.json:/etc/atlas/platform.json:ro\n"
    CTL_MOUNT = "      - ctl:/run/atlas-ctl\n"
    AGENT_RESET_MOUNT = "      - ${CONTEXT_DIR}/controller/odyssey-reset:/usr/local/bin/odyssey-reset:ro\n"
    # sha256 of the controller every atlas sequence carried in environment/controller/ before the
    # platform owned it (2026-12-06). Compile replaces it; any other copy would be silently dropped.
    LEGACY_CONTROLLERS = frozenset({"a27a9acabd099a32d970f4892d6ee3f22ef2fd6913dae915ceefc7dea63d5eaa"})

    def base_components(self, seq: Sequence) -> set[str]:
        return {p.stem for p in (seq.environment.base_tree / "deploy" / "components").glob("*.py")
                if not p.name.startswith("_")}

    def check(self, seq: Sequence) -> list[str]:
        """What test.sh relies on in main (PLATFORMS.md, "Privileges"): no preloaded library, and
        /shared read-only (test.sh reads the agent's key there as root); and what compile needs to
        install the platform's controller and the agent's reset command."""
        context = seq.environment.context
        if context is None or not (context / "docker-compose.yaml").is_file():
            return []
        compose = (context / "docker-compose.yaml").read_text()
        services = compose_services(compose)
        main = services.get("main", "")
        dockerfile = context / "Dockerfile"
        image = dockerfile.read_text().replace("\\\n", " ") if dockerfile.is_file() else ""
        problems = []
        own = context / self.CONTROLLER_DIR / "controller.py"
        if own.is_file() and hashlib.sha256(own.read_bytes()).hexdigest() not in (
                self.LEGACY_CONTROLLERS | {hashlib.sha256(self.CONTROLLER.read_bytes()).hexdigest()}):
            problems.append(f"{own}: compile replaces it with the platform's controller ({self.CONTROLLER}); "
                            f"move what it adds into [platform].post_setup, then delete it")
        if services.get("atlas-controller", "").count(self.TOKENS_MOUNT) != 1 or compose.count(self.TOKENS_MOUNT) != 1:
            problems.append(f"docker-compose.yaml: atlas-controller must mount the step tokens once "
                            f"({self.TOKENS_MOUNT.strip()}); compile mounts platform.json beside it")
        if main.count(self.CTL_MOUNT) != 1 or compose.count(self.CTL_MOUNT) != 1:
            problems.append(f"docker-compose.yaml: main must mount the ctl volume once ({self.CTL_MOUNT.strip()}); "
                            f"compile mounts odyssey-reset beside it")
        if re.search(r"\bLD_(PRELOAD|AUDIT)\b|ld\.so\.preload", main + image):
            problems.append("main may not preload libraries (LD_PRELOAD, LD_AUDIT or /etc/ld.so.preload in "
                            "docker-compose.yaml or the Dockerfile): test.sh refuses to grade under one")
        if main and not re.search(r"^\s*- shared:/shared:ro\s*$", main, re.M):
            problems.append("docker-compose.yaml: main must mount the shared volume read-only (- shared:/shared:ro): "
                            "test.sh reads the agent's key from it as root")
        return problems

    def prepare_environment(self, env_dir: Path, seq: Sequence) -> None:
        """The platform's controller and the agent's reset command, in place of the sequence's own
        controller: the controller image copies controller/controller.py (every atlas Dockerfile)."""
        target = env_dir / self.CONTROLLER_DIR
        target.mkdir(exist_ok=True)
        shutil.copy2(self.CONTROLLER, target / "controller.py")
        shutil.copy2(self.AGENT_RESET_CLI, target / "odyssey-reset")
        (target / "odyssey-reset").chmod(0o755)
        (target / self.CONFIG).write_text(json.dumps({"post_setup": seq.platform.post_setup, "deploy": self.DEPLOY,
                                                      "workdir": seq.workdir, "grade_resets": self.grade_resets(seq)},
                                                     indent=1) + "\n")
        compose = env_dir / "docker-compose.yaml"
        text = compose.read_text()
        for anchor, line, service in ((self.TOKENS_MOUNT, self.CONFIG_MOUNT, "atlas-controller"),
                                      (self.CTL_MOUNT, self.AGENT_RESET_MOUNT, "main")):
            if text.count(anchor) != 1 or anchor not in compose_services(text).get(service, ""):
                raise SystemExit(f"{compose}: {service} must have the line {anchor.strip()!r} once")
            text = text.replace(anchor, anchor + line)
        compose.write_text(text)

    def copy_grader_lib(self, dest: Path, seq: Sequence) -> None:
        shutil.copytree(GRADER_LIB, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        shutil.copy2(DROP_HELPER, dest / DROP_HELPER.name)


class ComposePlatform(Platform):
    kind = "compose"
    reset_phrase = "its services and their data are reset and rebuilt"
    guard_command = '    command: ["python3", "-I", "/opt/odyssey-platform/guard.py"]\n'
    tokens_file = "odyssey-platform/tokens.json"
    template_dirs = (TEMPLATES / "compose", TEMPLATES, ODYSSEY_TEMPLATES)

    COMPOSE_FILE = "docker-compose.yaml"
    PLATFORM_DIR = "odyssey-platform"        # added to every compiled task's environment/
    CONTROLLER = "odyssey-controller"        # its compose service
    HOOK = "platform/credentials"            # the sequence's credentials hook, under environment/
    DATABASE_INIT = "database.sql"           # [platform].database_init, as graders get it in ATLAS_LIB
    SECCOMP = "seccomp-browser.json"         # the platform's profile for a sandboxed browser in main
    agent_reset = True
    # main's mount of the platform's guard, which every compose file has (check), and the agent's
    # reset command, which compile mounts beside it: read-only, on PATH.
    GUARD_MOUNT = "      - ${CONTEXT_DIR}/odyssey-platform/guard.py:/opt/odyssey-platform/guard.py:ro\n"
    AGENT_RESET_CLI = "odyssey-reset"
    AGENT_RESET_MOUNT = "      - ${CONTEXT_DIR}/odyssey-platform/odyssey-reset:/usr/local/bin/odyssey-reset:ro\n"
    SOURCE = TEMPLATES / "compose" / "odyssey-platform"
    GRADER_HELPER = TEMPLATES / "compose" / "compose_grader.py"
    BLOB_CLIENT = TEMPLATES / "compose" / "blob_client.py"   # graders' stdlib client of the platform blob store
    BLOBSTORE = f"{PLATFORM_DIR}/blobstore"  # the platform blob store's source, a named build context
    DROP_HELPER = DROP_HELPER                # the privilege drop compose_grader runs everything through
    ACCOUNTS = "accounts.json"               # [platform].accounts (name -> uid), as graders get it in ATLAS_LIB
    # The atlas helper module needs boto3 and LocalStack; compose graders use compose_grader.py.
    ATLAS_ONLY = ("atlas_grader.py",)

    def check(self, seq: Sequence) -> list[str]:
        env = seq.environment
        if env.context is None:
            return ["the compose platform needs [environment].context (its docker-compose.yaml declares the services)"]
        problems: list[str] = []
        compose = env.context / self.COMPOSE_FILE
        if not compose.is_file():
            return [f"the compose platform needs {compose}"]
        if (env.context / self.PLATFORM_DIR).exists():
            problems.append(f"{env.context / self.PLATFORM_DIR}: the name is reserved for the platform files "
                            f"compile adds to every task")
        hook = env.context / self.HOOK
        if not hook.is_file() or not hook.stat().st_mode & 0o111:
            problems.append(f"{hook}: the credentials hook is missing or not executable")
        services = compose_services(compose.read_text())
        for name in ("main", self.CONTROLLER, *seq.platform.reset):
            if name not in services:
                problems.append(f"{compose.name}: no service {name!r}")
        main = services.get("main", "")
        if "main" in services and self.guard_command not in main:
            problems.append(f"{compose.name}: main must run the platform's guard as PID 1 "
                            f"({self.guard_command.strip()})")
        if "main" in services and self.GUARD_MOUNT not in main:
            problems.append(f"{compose.name}: main must mount the platform's guard read-only "
                            f"({self.GUARD_MOUNT.strip()}); compile mounts odyssey-reset beside it")
        if "docker.sock" in main:
            problems.append(f"{compose.name}: main may not mount the Docker socket (only the controller holds it)")
        if "main" in services and not re.search(r"^\s*- shared:/shared:ro\s*$", main, re.M):
            problems.append(f"{compose.name}: main must mount the shared volume read-only (- shared:/shared:ro): "
                            f"test.sh reads the agent's identity from it as root")
        dockerfile = env.context / "Dockerfile"
        image = dockerfile.read_text().replace("\\\n", " ") if dockerfile.is_file() else ""
        if re.search(r"\bLD_(PRELOAD|AUDIT)\b|ld\.so\.preload", main + image):
            problems.append(f"main may not preload libraries (LD_PRELOAD, LD_AUDIT or /etc/ld.so.preload in "
                            f"{compose.name} or the Dockerfile): test.sh refuses to grade under one")
        for name, uid in seq.platform.accounts:
            if not re.search(rf"^(?=.*(--uid[= ]|-u ){uid}\b)(?=.*\b{re.escape(name)}\b).*$", image, re.M):
                problems.append(f"{dockerfile}: create the grader account {name} with uid {uid} and a group of the "
                                f"same number (e.g. groupadd --gid {uid} {name} && useradd --uid {uid} --gid {uid} "
                                f"--no-create-home --shell /usr/sbin/nologin {name}), as [platform].accounts declares")
        if re.search(r"privileged:\s*true|unconfined", main):
            problems.append(f"{compose.name}: main may not be privileged or unconfined")
        for profile in re.findall(r"seccomp[=:]\s*(\S+?)[\"']?\s*$", main, re.M):
            if profile != f"${{CONTEXT_DIR}}/{self.PLATFORM_DIR}/{self.SECCOMP}":
                problems.append(f"{compose.name}: main's seccomp profile may only be the platform's "
                                f"(${{CONTEXT_DIR}}/{self.PLATFORM_DIR}/{self.SECCOMP}), not {profile}")
        init = seq.platform.database_init
        if init and not (env.context / init).is_file():
            problems.append(f"[platform].database_init {init}: no such file under {env.context}")
        if self.CONTROLLER in services and not re.search(r"^    network_mode: none\s*$", services[self.CONTROLLER], re.M):
            problems.append(f"{compose.name}: {self.CONTROLLER} must have network_mode: none")
        # A service built from the platform blob store keeps no state outside its tmpfs, so a restart
        # is a reset to its seed (docs/design/PLATFORM-BLOBSTORE.md section 5).
        # A service that only builds with the store (a production stage running it in generator mode
        # behind a Postgres image) is not one: the store is the service whose healthcheck runs it.
        for name, block in services.items():
            if self.BLOBSTORE not in block or not re.search(r"healthcheck:[^\n]*\n?[^\n]*blobstore", block):
                continue
            if not re.search(r"^\s*read_only:\s*true\s*$", block, re.M):
                problems.append(f"{compose.name}: {name} (the platform blob store) must be read_only: true")
            for path in ("/data", "/run/blob"):
                if not re.search(rf"^\s*-\s*[\"']?{re.escape(path)}(:[^\s\"']*)?[\"']?\s*$", block, re.M):
                    problems.append(f"{compose.name}: {name} (the platform blob store) needs tmpfs {path}")
        return problems

    def prepare_environment(self, env_dir: Path, seq: Sequence) -> None:
        target = env_dir / self.PLATFORM_DIR
        if target.exists():
            raise SystemExit(f"{seq.environment.context / self.PLATFORM_DIR} is reserved for the platform's own files")
        shutil.copytree(self.SOURCE, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
        (target / "platform.json").write_text(json.dumps({"reset": list(seq.platform.reset),
                                                          "deploy": seq.platform.deploy,
                                                          "grade_resets": self.grade_resets(seq)}, indent=1) + "\n")
        # The agent's reset command on main's PATH, mounted read-only from the platform's files.
        compose = env_dir / self.COMPOSE_FILE
        text = compose.read_text()
        main = compose_services(text).get("main", "")
        if self.GUARD_MOUNT not in main or text.count(self.GUARD_MOUNT) != 1:
            raise SystemExit(f"{compose}: main must mount the platform's guard once ({self.GUARD_MOUNT.strip()})")
        compose.write_text(text.replace(self.GUARD_MOUNT, self.GUARD_MOUNT + self.AGENT_RESET_MOUNT))
        # The agent's image never needs these files, and tokens.json (hashes of the step tokens)
        # stays out of its build context.
        ignore = env_dir / ".dockerignore"
        text = ignore.read_text() if ignore.is_file() else ""
        if self.PLATFORM_DIR not in text.splitlines():
            ignore.write_text(text + ("" if not text or text.endswith("\n") else "\n") + self.PLATFORM_DIR + "\n")

    def copy_grader_lib(self, dest: Path, seq: Sequence) -> None:
        shutil.copytree(GRADER_LIB, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", *self.ATLAS_ONLY))
        shutil.copy2(self.GRADER_HELPER, dest / self.GRADER_HELPER.name)
        shutil.copy2(self.BLOB_CLIENT, dest / self.BLOB_CLIENT.name)
        shutil.copy2(self.DROP_HELPER, dest / self.DROP_HELPER.name)
        (dest / self.ACCOUNTS).write_text(json.dumps(dict(seq.platform.accounts), indent=1, sort_keys=True) + "\n")
        if seq.platform.database_init:
            # What every database of the system's Postgres gets (compose_grader.scratch_database).
            shutil.copy2(seq.environment.context / seq.platform.database_init, dest / self.DATABASE_INIT)

    def setup_config(self, seq: Sequence) -> dict:
        return {"ATLAS_DEPLOY_COMMAND": seq.platform.deploy}

    def solve_config(self, seq: Sequence) -> dict:
        return {"ATLAS_DEPLOY_COMMAND": seq.platform.deploy}


def compose_services(text: str) -> dict[str, str]:
    """The top-level services of a compose file and the text of each one's block.

    A line reader, not a YAML parser (the tooling has no dependencies): it expects the layout
    the starter files use, `services:` at the top level and each service name indented by two
    spaces.
    """
    services: dict[str, str] = {}
    inside, current = False, None
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line[0].isspace():
            inside, current = line.split("#", 1)[0].strip() == "services:", None
            continue
        if not inside:
            continue
        match = re.match(r"^  ([A-Za-z0-9][A-Za-z0-9_.-]*):\s*(#.*)?$", line)
        if match:
            current = match.group(1)
            services[current] = ""
        elif current is not None:
            services[current] += line + "\n"
    return services


ATLAS = AtlasPlatform()
COMPOSE = ComposePlatform()
PLATFORMS = {p.kind: p for p in (ATLAS, COMPOSE)}


def for_sequence(seq: Sequence) -> Platform:
    return PLATFORMS[seq.platform.kind]

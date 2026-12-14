# atlas-commerce images, built by Harbor from this context (see docker-compose.yaml).
#   target `agent`       the main container: the workstation the agent uses, the repository at /app
#   target `controller`  the trusted reset controller (no network; Docker socket)
# The build needs network (apt, the AWS CLI, PyPI, npm, the Docker CLI); nothing that runs in a
# trial downloads anything. Everything a grader needs is installed here, in /opt/atlas-grader.
# terraplane: the atlas images plus one stage, `opentofu` (OpenTofu, the AWS provider, conftest,
# python-hcl2), between `toolchain` and `agent`; the controller replays the account's production world.

FROM public.ecr.aws/ubuntu/ubuntu:24.04@sha256:c7961894220d8080d1cfe3e885299049fe90eed4715f78ff9a9a784e5d800359 AS toolchain

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl unzip zip jq less git patch python3 python3-pip python3-venv nodejs npm \
    && rm -rf /var/lib/apt/lists/*

ARG AWSCLI_VERSION=2.27.50
RUN case "$(uname -m)" in x86_64) a=x86_64;; aarch64) a=aarch64;; *) echo "unsupported arch" >&2; exit 1;; esac \
    && curl -fsSL "https://awscli.amazonaws.com/awscli-exe-linux-${a}-${AWSCLI_VERSION}.zip" -o /tmp/awscliv2.zip \
    && unzip -q /tmp/awscliv2.zip -d /tmp && /tmp/aws/install && rm -rf /tmp/aws /tmp/awscliv2.zip

# The workstation's Python toolchain (boto3/botocore, awscli-local, requests, pyyaml and uv).
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir \
      boto3==1.35.99 botocore==1.35.99 awscli-local==0.22.0 requests==2.32.3 pyyaml==6.0.2 uv==0.9.7

# Graders' toolchain, so no test.sh downloads anything at grade time.
RUN python3 -m venv /opt/atlas-grader && /opt/atlas-grader/bin/pip install --no-cache-dir \
      pytest==8.4.1 pytest-json-ctrf==0.3.5 boto3==1.35.99 botocore==1.35.99 requests==2.32.3 pyyaml==6.0.2

# IAM policy gate toolchain of ATL-6's iam_gate.py (node >= 18, pinned engine).
RUN node -e 'process.exit(parseInt(process.versions.node.split(".")[0],10) >= 18 ? 0 : 1)' \
    && mkdir -p /opt/iam-gate \
    && npm install --prefix /opt/iam-gate --silent \
         @cloud-copilot/iam-simulate@0.1.154 @cloud-copilot/iam-data@0.19.202606021 \
    && ln -s /opt/iam-gate/node_modules /node_modules

# --- the trusted controller ------------------------------------------------------------------
FROM toolchain AS controller
ARG DOCKER_CLI_VERSION=27.5.1
RUN case "$(uname -m)" in x86_64) a=x86_64;; aarch64) a=aarch64;; *) exit 1;; esac \
    && curl -fsSL "https://download.docker.com/linux/static/stable/${a}/docker-${DOCKER_CLI_VERSION}.tgz" \
       | tar -xz -C /usr/local/bin --strip-components=1 docker/docker \
    && docker --version
COPY controller/controller.py /opt/atlas-controller/controller.py
# terraplane: the sample account's production world (platform side only; never in the workstation
# image): its data and CloudTrail export, generated here from account/ (generate.py).
COPY account/ /opt/terraplane-account/
RUN python3 /opt/terraplane-account/generate.py /opt/terraplane-account/account.json.gz
CMD ["python3", "-u", "/opt/atlas-controller/controller.py"]

# --- terraplane's infrastructure toolchain ---------------------------------------------------------
# OpenTofu 1.8.5 (MPL-2.0); the hashicorp/aws provider 5.82.2 from registry.opentofu.org as a
# filesystem mirror (packed) plus an unpacked plugin cache that `tofu init` links from, so no init
# touches the network; conftest 0.56.0 (OPA); python-hcl2 for planectl's static rules. Every
# download is pinned by sha256 for each architecture.
FROM toolchain AS opentofu
ARG TOFU_VERSION=1.8.5
ARG TOFU_SHA256_amd64=e2951ba6be8ae9427aabbd5c6f243855e8b526cb2ae6bc33a05dae22d7e82632
ARG TOFU_SHA256_arm64=2535e8d4979806cbf79a1b704dccf1fae45b4d50ccaee3e54c1771044db4a573
ARG CONFTEST_VERSION=0.56.0
ARG CONFTEST_SHA256_amd64=620f41640d63bbde1646a108ce2816ba54c980466ceebb7e754dda2d508e8cd5
ARG CONFTEST_SHA256_arm64=86334e4ca57b991f0dca0dd3d011270edda50fdff2b2e208954ea639bb1c99ec
ARG AWS_PROVIDER_VERSION=5.82.2
ARG AWS_PROVIDER_SHA256_amd64=0c662b1f27119941e2329155070c8a81f6979e3d5e98296949f373c46487d84e
ARG AWS_PROVIDER_SHA256_arm64=a805e26eb7f58e46b130decab79c0871dfd73206d7bd6c1793e27c2dc35fd8b6
RUN set -eu; \
    case "$(uname -m)" in x86_64) a=amd64; c=x86_64;; aarch64) a=arm64; c=arm64;; *) echo "unsupported arch" >&2; exit 1;; esac; \
    eval "ts=\$TOFU_SHA256_$a; cs=\$CONFTEST_SHA256_$a; ps=\$AWS_PROVIDER_SHA256_$a"; \
    curl -fsSL -o /tmp/tofu.zip "https://github.com/opentofu/opentofu/releases/download/v${TOFU_VERSION}/tofu_${TOFU_VERSION}_linux_${a}.zip"; \
    echo "$ts  /tmp/tofu.zip" | sha256sum -c -; \
    unzip -q -o /tmp/tofu.zip tofu -d /usr/local/bin && chmod 0755 /usr/local/bin/tofu && rm /tmp/tofu.zip; \
    curl -fsSL -o /tmp/conftest.tgz "https://github.com/open-policy-agent/conftest/releases/download/v${CONFTEST_VERSION}/conftest_${CONFTEST_VERSION}_Linux_${c}.tar.gz"; \
    echo "$cs  /tmp/conftest.tgz" | sha256sum -c -; \
    tar -xzf /tmp/conftest.tgz -C /usr/local/bin conftest && chmod 0755 /usr/local/bin/conftest && rm /tmp/conftest.tgz; \
    m=/opt/tofu/mirror/registry.opentofu.org/hashicorp/aws; mkdir -p "$m" /opt/tofu/plugin-cache; \
    z="$m/terraform-provider-aws_${AWS_PROVIDER_VERSION}_linux_${a}.zip"; \
    curl -fsSL -o "$z" "https://github.com/opentofu/terraform-provider-aws/releases/download/v${AWS_PROVIDER_VERSION}/terraform-provider-aws_${AWS_PROVIDER_VERSION}_linux_${a}.zip"; \
    echo "$ps  $z" | sha256sum -c -; \
    printf '%s\n' \
      '# OpenTofu CLI configuration of this workstation: the AWS provider comes from the filesystem' \
      '# mirror baked into the image, never from the network, and is linked from the plugin cache.' \
      'plugin_cache_dir = "/opt/tofu/plugin-cache"' \
      '' \
      'provider_installation {' \
      '  filesystem_mirror {' \
      '    path    = "/opt/tofu/mirror"' \
      '    include = ["registry.opentofu.org/hashicorp/aws"]' \
      '  }' \
      '}' > /etc/tofu.rc; \
    w="$(mktemp -d)"; \
    printf 'terraform {\n  required_providers {\n    aws = {\n      source  = "hashicorp/aws"\n      version = "%s"\n    }\n  }\n}\n' "$AWS_PROVIDER_VERSION" > "$w/main.tf"; \
    (cd "$w" && TF_CLI_CONFIG_FILE=/etc/tofu.rc TF_DATA_DIR="$w/.tf" tofu init -input=false -backend=false -no-color > "$w/init.log" 2>&1) || { cat "$w/init.log"; exit 1; }; \
    rm -rf "$w"; chmod -R a+rX /opt/tofu; \
    tofu version; conftest --version; ls /opt/tofu/plugin-cache/registry.opentofu.org/hashicorp/aws/${AWS_PROVIDER_VERSION}/linux_${a}/
RUN /opt/venv/bin/pip install --no-cache-dir python-hcl2==7.3.1 lark==1.3.1

# --- the agent's workstation (Harbor's `main`) ----------------------------------------------------
FROM opentofu AS agent
ENV PATH="/opt/venv/bin:${PATH}" \
    AWS_DEFAULT_REGION=us-east-1 \
    AWS_ENDPOINT_URL=http://localstack:4566 \
    AWS_SHARED_CREDENTIALS_FILE=/shared/agent/credentials \
    AWS_PAGER="" \
    TF_CLI_CONFIG_FILE=/etc/tofu.rc
RUN mkdir -p /root/.aws && printf '[default]\nregion = us-east-1\noutput = json\n' > /root/.aws/config \
    && git config --system user.name "Atlas Developer" \
    && git config --system user.email "developer@atlas-commerce.invalid" \
    && git config --system init.defaultBranch main
COPY platform/guard.py /opt/atlas/guard.py
# The repository: the base snapshot, as a git repository with one commit, and its pristine
# copy for the step scripts (SPEC section 3, image contract).
COPY repo/ /app/
RUN mkdir -p /opt/odyssey /memory \
    && tar -czf /opt/odyssey/base.tar.gz -C /app . \
    && cd /app \
    && GIT_AUTHOR_DATE='2024-01-01T00:00:00+0000' GIT_COMMITTER_DATE='2024-01-01T00:00:00+0000' \
       GIT_AUTHOR_NAME=Maintainers GIT_AUTHOR_EMAIL=maintainers@localhost \
       GIT_COMMITTER_NAME=Maintainers GIT_COMMITTER_EMAIL=maintainers@localhost \
       sh -c 'git init -q && git add -A && git commit -q -m "Initial commit"'
WORKDIR /app
CMD ["python3", "-I", "/opt/atlas/guard.py"]

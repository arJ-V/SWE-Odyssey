# Everyday entry points for this repository. Every target runs a tool that already exists: the gate
# and the commands are bin/planectl's, the reports are tools/*. `make help` lists them.
#
# Nothing here deploys or applies; applies go through bin/planectl apply and deploy/deploy.py
# (docs/runbooks/apply.md). Targets that read the account (verify, the reports) use the AWS endpoint
# and credentials of the environment, like bin/planectl.

PLANECTL ?= bin/planectl
PYTHON   ?= python3
PYTEST   ?= $(shell command -v pytest 2>/dev/null || echo $(PYTHON) -m pytest)
CONFTEST ?= conftest
TOFU     ?= tofu
# Reports stay out of the repository (docs/runbooks/planectl-commands.md).
REPORTS  ?= $(HOME)/.cache/planectl/reports
ENV      ?=

ENV_ARGS := $(if $(ENV),--env $(ENV),)

.DEFAULT_GOAL := help
.PHONY: help check verify-static verify verify-all policy-test fmt fmt-check test test-gate test-tools \
        tagaudit owners inventory costreport access-review waivers reports clean

help: ## list the targets
	@awk 'BEGIN {FS = ":.*## "} /^[a-z-]+:.*## / {printf "  %-16s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

check: verify-static policy-test test tagaudit fmt-check ## everything the review pipeline runs without AWS

# --- the gate -----------------------------------------------------------------------------------------

verify-static: ## the static rules (H1-H5), no AWS; the pipeline runs this on every change
	$(PLANECTL) verify --static

verify: ## the gate on the stacks this change affects: plans, policies, no-destroy, provenance
	$(PLANECTL) verify

verify-all: ## the gate on every stack
	$(PLANECTL) verify --all

policy-test: ## the policy tests (conftest verify over policies/)
	$(CONFTEST) verify --no-color --policy policies

fmt: ## format the HCL of the stacks (published module versions are never rewritten)
	$(TOFU) fmt -recursive stacks

fmt-check: ## fail on unformatted HCL in stacks and modules
	$(TOFU) fmt -check -recursive stacks modules

# --- tests ----------------------------------------------------------------------------------------------

test: ## every Python test: planectl, the gate rules and the tools (no AWS)
	$(PYTEST) -p no:cacheprovider -q tests tools

test-gate: ## the static rules' tests only
	$(PYTEST) -p no:cacheprovider -q tests/gate

test-tools: ## the tools' tests only
	$(PYTEST) -p no:cacheprovider -q tools

# --- reports (stdout, or files under $(REPORTS)) --------------------------------------------------------

tagaudit: ## tags, data classes and CODEOWNERS against the catalog (code only)
	$(PYTHON) tools/tagaudit/tagaudit.py

owners: ## teams, their services, tiers and environments
	$(PYTHON) tools/tagaudit/tagaudit.py --owners

inventory: ## the asset register from state (ENV=prod for one environment)
	$(PYTHON) tools/inventory/inventory.py $(ENV_ARGS)

costreport: ## fixed monthly cost by owner, from state
	$(PYTHON) tools/costreport/costreport.py $(ENV_ARGS)

access-review: ## the access review's findings, from state
	$(PYTHON) tools/access-review/access_review.py --findings $(ENV_ARGS)

waivers: ## standing waivers by expiry date
	$(PLANECTL) waivers expiring

reports: ## the monthly set, written to $(REPORTS)/<date>/
	@d="$(REPORTS)/$$(date +%Y-%m-%d)"; mkdir -p "$$d"; \
	$(PYTHON) tools/inventory/inventory.py --format csv --out "$$d/inventory.csv"; \
	$(PYTHON) tools/inventory/inventory.py --summary owner --out "$$d/inventory-by-owner.txt"; \
	$(PYTHON) tools/costreport/costreport.py --format json --out "$$d/cost.json"; \
	$(PYTHON) tools/access-review/access_review.py --format json --out "$$d/access.json"; \
	$(PYTHON) tools/tagaudit/tagaudit.py --format json > "$$d/tagaudit.json"; \
	echo "reports in $$d"

clean: ## remove the Python caches tests and tools leave in the tree
	find bin planectl gate deploy tests tools -name __pycache__ -type d -prune -exec rm -r {} +

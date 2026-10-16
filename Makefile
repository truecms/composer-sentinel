.PHONY: help build smoke smoke-min smoke-agg smoke-reset fix-lock

# Image/tag
IMAGE ?= composer-sentinel

# Committed fixture source and ephemeral (gitignored) working copies
FIXTURE_SRC := .tests/smoke/min-advisory
FIXTURE_DIR := smoke-nogit/min-advisory
REMOTE_REPO := smoke-nogit/min-advisory-remote.git

help:
	@echo "Targets:"
	@echo "  build        Build the Docker image ($(IMAGE))"
	@echo "  smoke        Run full smoke: minimal advisory (T013/T014) + aggregator (T011/T012)"
	@echo "  smoke-min    Run Sentinel end-to-end on minimal advisory fixture (uses local bare remote)"
	@echo "  smoke-agg    Run aggregator on prepared request to demo Renovate guard + summary"
	@echo "  smoke-reset  Reset the fixture repo state and local bare remote"
	@echo "  fix-lock     Ensure composer.lock exists for the fixture"

build:
	@docker build -t $(IMAGE) .

smoke: build smoke-reset fix-lock smoke-min smoke-agg

# Prepare a clean local origin and fixture repo, then push main.
smoke-reset:
	@echo "[smoke-reset] Resetting local bare remote and fixture repo"
	@rm -rf $(REMOTE_REPO)
	@mkdir -p $(REMOTE_REPO)
	@git -C $(REMOTE_REPO) init --bare -q
	@rm -rf $(FIXTURE_DIR)
	@mkdir -p $(dir $(FIXTURE_DIR))
	@cp -R $(FIXTURE_SRC) $(FIXTURE_DIR)
	@cd $(FIXTURE_DIR) \
		&& git init -q \
		&& git config user.name "Sentinel Smoke" \
		&& git config user.email "smoke@example.com" \
		&& git add -A \
		&& git commit -m "chore: initial" -q \
		&& git branch -M main \
		&& git remote add origin "$(abspath $(REMOTE_REPO))" \
		&& git push -u origin main -q

# Ensure the lockfile exists and is up to date with composer.json
fix-lock: build
	@echo "[fix-lock] Ensuring composer.lock for fixture"
	@docker run --rm --entrypoint bash -w /workspace \
		-v "$(abspath $(FIXTURE_DIR))":/workspace $(IMAGE) \
		-lc 'composer update --no-interaction --no-plugins --no-scripts'

# Run sentinel against the fixture, wiring the local bare remote inside the container
smoke-min: build
	@echo "[smoke-min] Running Sentinel on minimal advisory fixture (T013/T014)"
	@docker run --rm --entrypoint bash \
		-e GITHUB_REPOSITORY=smoke/min-advisory \
		-e GITHUB_WORKSPACE=/target \
		-v "$(abspath $(FIXTURE_DIR))":/target \
		-v "$(abspath $(REMOTE_REPO))":/remote \
		$(IMAGE) -lc 'git config --global --add safe.directory /target && git config --global --add safe.directory /remote && git -C /target remote set-url origin /remote && /entrypoint.sh sentinel --output json' \
		| awk 'BEGIN{p=0} /^\{"pr"/{p=1} p' | tee $(FIXTURE_DIR)/run-output.json
	@jq -e '.summary.resolved | type == "array"' $(FIXTURE_DIR)/run-output.json >/dev/null \
		|| { echo "[smoke-min] Invalid or missing sentinel JSON output"; exit 1; }
	@echo "[smoke-min] Output saved to $(FIXTURE_DIR)/run-output.json"

# Run the aggregator to exercise Renovate guard + PR section rendering (T011/T012)
smoke-agg: build
	@echo "[smoke-agg] Running aggregator on prepared request"
	@test -f $(FIXTURE_DIR)/run-request.json || { echo "Missing $(FIXTURE_DIR)/run-request.json"; exit 1; }
	@docker run --rm --entrypoint bash \
		-v "$(abspath $(FIXTURE_DIR))":/data \
		$(IMAGE) -lc '/workspace/src/sentinel.sh --request /data/run-request.json --output json' \
		| tee $(FIXTURE_DIR)/agg-output.json
	@jq -e '.summary.resolved | type == "array"' $(FIXTURE_DIR)/agg-output.json >/dev/null \
		|| { echo "[smoke-agg] Invalid or missing aggregator JSON output"; exit 1; }
	@echo "[smoke-agg] Output saved to $(FIXTURE_DIR)/agg-output.json"

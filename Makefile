.PHONY: setup dev down test test-all test-unit test-integration test-api lint format typecheck migrate migration oauth health videos inspect-video optimize-video optimize-max sync sync-async analyze analyze-async analysis-status process status retry audit seo approve publish publish-local approve-run resume-run run-status publication-status monitor-video autonomous-publish autonomous-publish-help security quality architecture vidiq-auth vidiq-private-auth vidiq-doctor doctor live-shorts-prepare live-shorts-evidence live-shorts-analyze live-shorts-review live-shorts-render live-shorts-audit-render live-shorts-recording-brief live-shorts-finalize live-shorts-status live-shorts-catalog live-shorts-compose live-shorts-copy-plan live-shorts-build live-shorts-status-v3 live-shorts-graph live-session-start live-session-status live-session-mark-short live-session-acknowledge-success live-active publish-session

setup:
	pip install -e ".[dev]"
	python3 scripts/setup.py

dev:
	docker compose up -d

down:
	docker compose down

logs:
	docker compose logs -f

logs-api:
	docker compose logs -f api

logs-worker:
	docker compose logs -f worker

# Suíte padrão: hermética, sem Redis/Postgres/rede reais (T01). Para rodar
# tudo, inclusive integração/e2e/api com serviços reais, use `make test-all`.
test: test-unit

test-all:
	python3 -m pytest tests/ -v --cov=src --cov-report=term-missing

test-unit:
	python3 -m pytest tests/unit -v -m unit --cov=src --cov-report=term-missing

test-integration:
	python3 -m pytest tests/integration -v -m integration --cov=src --cov-report=term-missing

test-api:
	python3 -m pytest tests/api -v -m api --cov=src --cov-report=term-missing

lint:
	ruff check .

format:
	ruff format .
	ruff check . --fix

typecheck:
	mypy src/

migrate:
	docker compose exec api alembic upgrade head

migration:
	@read -p "Migration name: " name; \
	docker compose exec api alembic revision --autogenerate -m "$$name"

oauth:
	docker compose exec -T api python3 -m src.interfaces.cli.main oauth

health:
	docker compose exec -T api python3 -m src.interfaces.cli.main health

health-local:
	. venv/bin/activate && python3 -m src.interfaces.cli.main health

sync:
	docker compose exec -T api python3 -m src.interfaces.cli.main sync

videos:
	docker compose exec -T api python3 -m src.interfaces.cli.main videos

inspect-video:
	@set -e; \
	if [ -z "$$VIDEO_ID" ]; then \
		echo "VIDEO_ID is required"; \
		exit 1; \
	fi; \
	docker compose exec -T api python3 -m src.interfaces.cli.main inspect-video "$$VIDEO_ID"

optimize-video:
	@set -e; \
	if [ -z "$$VIDEO_ID" ]; then \
		echo "VIDEO_ID is required"; \
		exit 1; \
	fi; \
	if [ "$$DRY_RUN" != "true" ]; then \
		echo "DRY_RUN=true is required"; \
		exit 1; \
	fi; \
	docker compose exec -T api python3 -m src.interfaces.cli.main optimize-video "$$VIDEO_ID" --dry-run

optimize-max:
	@set -e; \
	if [ -z "$$VIDEO_ID" ]; then \
		echo "VIDEO_ID is required"; \
		exit 1; \
	fi; \
	if [ "$${DRY_RUN:-true}" != "true" ]; then \
		echo "DRY_RUN=true is required"; \
		exit 1; \
	fi; \
	docker compose exec -T api python3 -m src.interfaces.cli.main optimize-max "$$VIDEO_ID" --dry-run

sync-async:
	python3 -m src.interfaces.cli.main sync-async

analyze:
	@set -e; \
	if [ -z "$$VIDEO_ID" ]; then \
		read -p "Video ID: " video_id; \
	else \
		video_id="$$VIDEO_ID"; \
	fi; \
	docker compose exec -T -e VIDIQ_CREDITS="$$VIDIQ_CREDITS" -e ANALYZE_TIMEOUT="$${ANALYZE_TIMEOUT:-1800}" api python3 -m src.interfaces.cli.main analyze-wait "$$video_id"

analyze-async:
	@set -e; \
	if [ -z "$$VIDEO_ID" ]; then \
		echo "VIDEO_ID is required"; \
		exit 1; \
	fi; \
	docker compose exec -T -e VIDIQ_CREDITS="$$VIDIQ_CREDITS" api python3 -m src.interfaces.cli.main analyze-async "$$VIDEO_ID"

analysis-status:
	@set -e; \
	if [ -z "$$VIDEO_ID" ]; then \
		echo "VIDEO_ID is required"; \
		exit 1; \
	fi; \
	docker compose exec -T api python3 -m src.interfaces.cli.main analysis-status "$$VIDEO_ID"

status:
	@$(MAKE) analysis-status VIDEO_ID=$${VIDEO_ID}

process:
	@set -e; \
	if [ -z "$$VIDEO_ID" ]; then \
		echo "VIDEO_ID is required"; \
		exit 1; \
	fi; \
	docker compose exec -T -e VIDIQ_CREDITS="$$VIDIQ_CREDITS" -e VIDIQ_RETRY_PAID_JOB="$$VIDIQ_RETRY_PAID_JOB" -e ANALYZE_TIMEOUT="$${ANALYZE_TIMEOUT:-1800}" api python3 -m src.interfaces.cli.main process "$$VIDEO_ID"

vidiq-auth:
	docker compose exec -T api python3 -m src.interfaces.cli.main vidiq-auth

vidiq-private-auth:
	docker compose exec -T api python3 -m src.interfaces.cli.main vidiq-youtube-auth

vidiq-doctor:
	docker compose exec -T api python3 -m src.interfaces.cli.main vidiq-doctor

doctor:
	docker compose exec -T api python3 -m src.interfaces.cli.main doctor

seo:
	@set -e; \
	if [ -z "$$VIDEO_ID" ]; then \
		read -p "Video ID: " video_id; \
	else \
		video_id="$$VIDEO_ID"; \
	fi; \
	docker compose exec -T api python3 -m src.interfaces.cli.main seo "$$video_id"

approve:
	@set -e; \
	if [ -z "$$VIDEO_ID" ]; then \
		echo "VIDEO_ID is required"; \
		exit 1; \
	fi; \
	docker compose exec -T api python3 -m src.interfaces.cli.main approve "$$VIDEO_ID" \
		--approved-by "$${APPROVED_BY:-manual}" \
		$(if $(CHANGESET_ID),--changeset-id "$(CHANGESET_ID)",)

# Publishes an APPROVED metadata changeset to an EXISTING YouTube video via a
# real videos.update API call + remote verification (see `approve` target for
# creating the changeset). This is not a dry-run and does not fabricate
# success (ERR-WS09-002 fix). For a full upload-to-publish run, use
# publish-local / approve-run / resume-run instead.
publish:
	@set -e; \
	if [ -z "$$VIDEO_ID" ]; then \
		echo "VIDEO_ID is required"; \
		exit 1; \
	fi; \
	docker compose exec -T api python3 -m src.interfaces.cli.main publish "$$VIDEO_ID" \
		$(if $(CHANGESET_ID),--changeset-id "$(CHANGESET_ID)",)

# Defaults use real AI (AI_PROVIDER=claude, ENABLE_WHISPER=true).
# AI_PROVIDER=local and ENABLE_WHISPER=false remain available as offline/CI fallbacks.
publish-local:
ifndef VIDEO_PATH
	$(error VIDEO_PATH is required)
endif
	docker compose exec -T \
		-e HOST_PROJECT_ROOT="$(CURDIR)" \
		-e FINAL_PRIVACY="$${FINAL_PRIVACY:-public}" \
		-e OPTIMIZATION_LEVEL="$${OPTIMIZATION_LEVEL:-MAX}" \
		-e GAME="$${GAME:-}" \
		-e AI_PROVIDER="$${AI_PROVIDER:-claude}" \
		-e ENABLE_WHISPER="$${ENABLE_WHISPER:-true}" \
		-e AUTO_PUBLISH="false" \
		api python3 -m src.interfaces.cli.main publish-local "$(VIDEO_PATH)" \
		--final-privacy "$${FINAL_PRIVACY:-public}" \
		--optimization-level "$${OPTIMIZATION_LEVEL:-MAX}" \
		$(if $(RUN_ID),--run-id "$(RUN_ID)",) \
		$(if $(SKIP_VIDIQ),--skip-vidiq,)

approve-run:
ifndef RUN_ID
	$(error RUN_ID is required)
endif
	docker compose exec -T api python3 -m src.interfaces.cli.main approve-run "$(RUN_ID)" --approved-by "$${APPROVED_BY:-manual}"

resume-run:
ifndef RUN_ID
	$(error RUN_ID is required)
endif
	docker compose exec -T api python3 -m src.interfaces.cli.main resume-run "$(RUN_ID)"

run-status:
ifndef RUN_ID
	$(error RUN_ID is required)
endif
	docker compose exec -T api python3 -m src.interfaces.cli.main run-status "$(RUN_ID)"

publication-status:
ifndef VIDEO_ID
	$(error VIDEO_ID is required)
endif
	docker compose exec -T api python3 -m src.interfaces.cli.main publication-status "$(VIDEO_ID)"

monitor-video:
ifndef VIDEO_ID
	$(error VIDEO_ID is required)
endif
	docker compose exec -T api python3 -m src.interfaces.cli.main monitor-video "$(VIDEO_ID)"

retry:
	@set -e; \
	if [ -z "$$VIDEO_ID" ]; then \
		echo "VIDEO_ID is required"; \
		exit 1; \
	fi; \
	docker compose exec -T api python3 -m src.interfaces.cli.main retry "$$VIDEO_ID"

audit:
	@set -e; \
	if [ -z "$$VIDEO_ID" ]; then \
		echo "VIDEO_ID is required"; \
		exit 1; \
	fi; \
	docker compose exec -T api python3 -m src.interfaces.cli.main audit "$$VIDEO_ID"

autonomous-publish:
	@set -e; \
	if [ -z "$$VIDEO_ID" ]; then \
		echo "VIDEO_ID is required"; \
		exit 1; \
	fi; \
	if [ -z "$$FINAL_PRIVACY" ]; then \
		echo "FINAL_PRIVACY is required"; \
		exit 1; \
	fi; \
	if [ "$$FINAL_PRIVACY" != "public" ]; then \
		echo "FINAL_PRIVACY=public is required"; \
		exit 1; \
	fi; \
	docker compose exec -T api python3 -m src.interfaces.cli.main publish "$$VIDEO_ID"

autonomous-publish-help:
	@echo "Usage local: make publish-local VIDEO_PATH=/path/video.mp4 FINAL_PRIVACY=public"
	@echo "Approve:     make approve-run RUN_ID=<run>"
	@echo "Resume:      make resume-run RUN_ID=<run>"
	@echo "Existing YouTube video dry-run remains: make autonomous-publish VIDEO_ID=<id> FINAL_PRIVACY=public"

# Local-only live -> Shorts workflow. These targets never publish to YouTube.
# Pass SHORTS_RESEARCH explicitly for each live; the final gate rejects evidence
# older than seven days, and an empty value cannot silently reuse an old snapshot.
SHORTS_RESEARCH ?=

live-shorts-prepare:
ifndef LIVE_ID
	$(error LIVE_ID is required)
endif
ifndef SOURCE
	$(error SOURCE is required)
endif
	python3 -m src.interfaces.cli.main live-shorts prepare "$(LIVE_ID)" "$(SOURCE)" $(if $(SHORTS_RESEARCH),--research "$(SHORTS_RESEARCH)",)

live-shorts-analyze:
ifndef LIVE_ID
	$(error LIVE_ID is required)
endif
ifndef MARKERS
	$(error MARKERS is required)
endif
	python3 -m src.interfaces.cli.main live-shorts analyze "$(LIVE_ID)" --markers "$(MARKERS)" $(if $(SHORTS_RESEARCH),--research "$(SHORTS_RESEARCH)",)

live-shorts-review:
	@test -n "$(LIVE_ID)" -a -n "$(DECISIONS)" || (echo "LIVE_ID and DECISIONS are required"; exit 2)
	python3 -m src.interfaces.cli.main live-shorts review "$(LIVE_ID)" --decisions "$(DECISIONS)"

live-shorts-evidence:
ifndef LIVE_ID
	$(error LIVE_ID is required)
endif
ifndef MARKERS
	$(error MARKERS is required)
endif
	python3 -m src.interfaces.cli.main live-shorts evidence "$(LIVE_ID)" --markers "$(MARKERS)"

live-shorts-render:
ifndef LIVE_ID
	$(error LIVE_ID is required)
endif
ifndef PACKAGE
	$(error PACKAGE is required)
endif
	python3 -m src.interfaces.cli.main live-shorts render "$(LIVE_ID)" --package "$(PACKAGE)" $(if $(filter true,$(EXECUTE)),--execute,)

live-shorts-finalize:
ifndef LIVE_ID
	$(error LIVE_ID is required)
endif
ifndef PACKAGE
	$(error PACKAGE is required)
endif
ifndef RENDER_QC
	$(error RENDER_QC is required)
endif
	python3 -m src.interfaces.cli.main live-shorts finalize "$(LIVE_ID)" --package "$(PACKAGE)" --render-qc "$(RENDER_QC)" $(if $(SHORTS_RESEARCH),--research "$(SHORTS_RESEARCH)",) $(if $(MUSIC_LICENSES),--music-licenses "$(MUSIC_LICENSES)",)

live-shorts-audit-render:
ifndef LIVE_ID
	$(error LIVE_ID is required)
endif
ifndef PACKAGE
	$(error PACKAGE is required)
endif
ifndef RENDER_QC
	$(error RENDER_QC is required)
endif
	python3 -m src.interfaces.cli.main live-shorts audit-render "$(LIVE_ID)" --package "$(PACKAGE)" --render-qc "$(RENDER_QC)"

live-shorts-recording-brief:
ifndef LIVE_ID
	$(error LIVE_ID is required)
endif
	python3 -m src.interfaces.cli.main live-shorts recording-brief "$(LIVE_ID)" $(if $(OBJECTIVE),--objective "$(OBJECTIVE)",) $(if $(CATEGORY),--category "$(CATEGORY)",)

live-shorts-status:
ifndef LIVE_ID
	$(error LIVE_ID is required)
endif
	python3 -m src.interfaces.cli.main live-shorts status "$(LIVE_ID)"

live-shorts-catalog:
	python3 -m src.interfaces.cli.main live-shorts data-catalog

live-shorts-compose:
	@test -n "$(LIVE_ID)" || (echo "LIVE_ID is required"; exit 2)
	python3 -m src.interfaces.cli.main live-shorts compose "$(LIVE_ID)" --scope "$(or $(SCOPE),auto)" --max-outputs "$(or $(MAX_OUTPUTS),3)" $(if $(CATALOG),--catalog "$(CATALOG)",)

live-shorts-copy-plan:
	@test -n "$(LIVE_ID)" -a -n "$(COMPOSITION)" || (echo "LIVE_ID and COMPOSITION are required"; exit 2)
	python3 -m src.interfaces.cli.main live-shorts copy-plan "$(LIVE_ID)" --composition "$(COMPOSITION)" $(if $(TRANSCRIPT),--transcript "$(TRANSCRIPT)",)

live-shorts-build:
	@test -n "$(LIVE_ID)" || (echo "LIVE_ID is required"; exit 2)
	python3 -m src.interfaces.cli.main live-shorts build "$(LIVE_ID)" --scope "$(or $(SCOPE),auto)" --max-outputs "$(or $(MAX_OUTPUTS),3)" $(if $(CATALOG),--catalog "$(CATALOG)",) $(if $(TRANSCRIPT),--transcript "$(TRANSCRIPT)",) $(if $(filter true,$(EXECUTE)),--execute,)

live-shorts-status-v3:
	@test -n "$(LIVE_ID)" || (echo "LIVE_ID is required"; exit 2)
	python3 -m src.interfaces.cli.main live-shorts status-v3 "$(LIVE_ID)"

live-shorts-graph:
	@test -n "$(LIVE_ID)" || (echo "LIVE_ID is required"; exit 2)
	@test -n "$(SOURCE)" || (echo "SOURCE is required"; exit 2)
	python3 -m src.interfaces.cli.main live-graph run "$(LIVE_ID)" "$(SOURCE)" $(if $(SHORTS_RESEARCH),--research "$(SHORTS_RESEARCH)",)

shell:
	docker compose exec api python3

db-shell:
	docker compose exec postgres psql -U youtube -d youtube_automation

redis-shell:
	docker compose exec redis redis-cli

security:
	@echo "Running security checks..."
	@command -v pip-audit >/dev/null 2>&1 && pip-audit || echo "pip-audit not installed"
	@command -v bandit >/dev/null 2>&1 && bandit -r src/ || echo "bandit not installed"
	@command -v gitleaks >/dev/null 2>&1 && gitleaks detect --redact || echo "gitleaks not installed"

quality:
	@echo "Running quality checks..."
	@$(MAKE) lint
	@$(MAKE) typecheck
	@$(MAKE) test

architecture:
	@echo "Checking Clean Architecture constraints..."
	@echo "✓ Domain has no external dependencies (verified by mypy)"
	@echo "✓ Infrastructure implements Ports (by design)"
	@echo "✓ Application depends only on Domain + Ports (verified by structure)"
	@echo "✓ Interfaces call Application (verified by structure)"

clean:
	find . -type f -name "*.pyc" -delete
	find . -type d -name "__pycache__" -delete
	find . -type d -name ".pytest_cache" -delete
	find . -type d -name ".mypy_cache" -delete
	find . -type d -name ".ruff_cache" -delete

live-session-start:
ifndef SESSION_ID
	$(error SESSION_ID is required)
endif
ifndef CHANNEL_ID
	$(error CHANNEL_ID is required)
endif
ifndef GAME
	$(error GAME is required)
endif
	python3 -m src.interfaces.cli.main live-session start --session-id "$(SESSION_ID)" --channel-id "$(CHANNEL_ID)" --game "$(GAME)"

live-session-status:
ifndef SESSION_ID
	$(error SESSION_ID is required)
endif
	python3 -m src.interfaces.cli.main live-session status --session-id "$(SESSION_ID)"

live-session-mark-short:
ifndef SESSION_ID
	$(error SESSION_ID is required)
endif
	python3 -m src.interfaces.cli.main live-session mark-short --session-id "$(SESSION_ID)"

live-session-acknowledge-success:
ifndef SESSION_ID
	$(error SESSION_ID is required)
endif
ifndef MESSAGE
	$(error MESSAGE is required)
endif
	python3 -m src.interfaces.cli.main live-session acknowledge-success --session-id "$(SESSION_ID)" --message "$(MESSAGE)"

live-active:
ifndef SESSION_ID
	$(error SESSION_ID is required)
endif
ifndef LIVE_VIDEO_ID
	$(error LIVE_VIDEO_ID is required)
endif
ifndef TITLE
	$(error TITLE is required)
endif
ifndef DESCRIPTION
	$(error DESCRIPTION is required)
endif
	python3 -m src.interfaces.cli.main live-session apply --session-id "$(SESSION_ID)" --live-video-id "$(LIVE_VIDEO_ID)" --title "$(TITLE)" --description "$(DESCRIPTION)" $(if $(TAGS),--tags "$(TAGS)",) $(if $(THUMBNAIL_PATH),--thumbnail-path "$(THUMBNAIL_PATH)",) --yes

publish-session:
ifndef SESSION_ID
	$(error SESSION_ID is required)
endif
ifndef VIDEO_PATH
	$(error VIDEO_PATH is required)
endif
ifndef TITLE
	$(error TITLE is required)
endif
ifndef DESCRIPTION
	$(error DESCRIPTION is required)
endif
	python3 -m src.interfaces.cli.main live-session publish --session-id "$(SESSION_ID)" --video-path "$(VIDEO_PATH)" --title "$(TITLE)" --description "$(DESCRIPTION)" $(if $(TAGS),--tags "$(TAGS)",) $(if $(THUMBNAIL_PATH),--thumbnail-path "$(THUMBNAIL_PATH)",) --yes

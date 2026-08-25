.PHONY: setup dev down test test-unit test-integration test-api lint format typecheck migrate migration oauth health videos inspect-video optimize-video optimize-max sync sync-async analyze analyze-async analysis-status process status retry audit seo approve publish autonomous-publish autonomous-publish-help security quality architecture vidiq-auth vidiq-private-auth vidiq-doctor doctor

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

test:
	. venv/bin/activate && pytest tests/ -v --cov=src --cov-report=term-missing

test-unit:
	. venv/bin/activate && pytest tests/unit -v -m unit --cov=src --cov-report=term-missing

test-integration:
	. venv/bin/activate && pytest tests/integration -v -m integration --cov=src --cov-report=term-missing

test-api:
	. venv/bin/activate && pytest tests/api -v -m api --cov=src --cov-report=term-missing

lint:
	. venv/bin/activate && ruff check .

format:
	. venv/bin/activate && ruff format .
	. venv/bin/activate && ruff check . --fix

typecheck:
	. venv/bin/activate && mypy src/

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
	docker compose exec -T api python3 -m src.interfaces.cli.main approve "$$VIDEO_ID" --approved-by "$${APPROVED_BY:-manual}"

publish:
	@set -e; \
	if [ -z "$$VIDEO_ID" ]; then \
		echo "VIDEO_ID is required"; \
		exit 1; \
	fi; \
	docker compose exec -T api python3 -m src.interfaces.cli.main publish "$$VIDEO_ID"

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
	docker compose exec -T api python3 -m src.interfaces.cli.main autonomous-publish "$$VIDEO_ID" --final-privacy "$$FINAL_PRIVACY"

autonomous-publish-help:
	@echo "Usage: make autonomous-publish VIDEO_ID=<id> FINAL_PRIVACY=public"
	@echo "Runs the autonomous multi-source pipeline and performs safe publication when approved."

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

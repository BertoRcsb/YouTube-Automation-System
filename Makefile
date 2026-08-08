.PHONY: setup dev down test lint format typecheck migrate migration oauth health sync analyze seo approve publish

setup:
	pip install -e ".[dev]"
	python scripts/setup.py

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
	pytest tests/ -v --cov=src

test-unit:
	pytest tests/unit -v --cov=src

test-integration:
	pytest tests/integration -v --cov=src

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
	python -m src.interfaces.cli.main oauth

health:
	python -m src.interfaces.cli.main health

sync:
	python -m src.interfaces.cli.main sync

analyze:
	@read -p "Video ID: " video_id; \
	python -m src.interfaces.cli.main analyze $$video_id

seo:
	@read -p "Video ID: " video_id; \
	python -m src.interfaces.cli.main seo $$video_id

approve:
	@read -p "Video ID: " video_id; \
	python -m src.interfaces.cli.main approve $$video_id

publish:
	@read -p "Video ID: " video_id; \
	python -m src.interfaces.cli.main publish $$video_id

shell:
	docker compose exec api python

db-shell:
	docker compose exec postgres psql -U youtube -d youtube_automation

redis-shell:
	docker compose exec redis redis-cli

clean:
	find . -type f -name "*.pyc" -delete
	find . -type d -name "__pycache__" -delete
	find . -type d -name ".pytest_cache" -delete
	find . -type d -name ".mypy_cache" -delete
	find . -type d -name ".ruff_cache" -delete

.PHONY: demo run collect serve test lint format-check validate compose-up compose-down

demo:
	python -m src.main run --source sample --as-of 2026-07-22T00:00:00Z --summary-provider rules

run:
	python -m src.main run --source auto

collect:
	python -m src.main collect

serve:
	python -m src.main serve --host 127.0.0.1 --port 8080

test:
	python -m pytest --cov=src --cov-report=term-missing

lint:
	python -m ruff check .

format-check:
	python -m ruff format --check .

validate:
	python scripts/validate_assets.py

compose-up:
	docker compose up --build

compose-down:
	docker compose down

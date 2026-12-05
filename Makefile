.PHONY: lint format-check typecheck schemas-check schemas test check clean

lint:
	uv run ruff check .

format-check:
	uv run ruff format --check .

typecheck:
	uv run mypy --strict src tests scripts

schemas:
	uv run python scripts/gen_schemas.py

schemas-check:
	uv run python scripts/gen_schemas.py --check

test:
	uv run pytest

check: lint format-check typecheck schemas-check test

clean:
	rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov

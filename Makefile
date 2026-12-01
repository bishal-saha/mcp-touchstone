.PHONY: check fmt test test-integration

check:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy
	uv run pytest

fmt:
	uv run ruff check --fix .
	uv run ruff format .

test:
	uv run pytest

test-integration:
	uv run pytest -m integration

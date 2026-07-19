.PHONY: install test coverage lint format format-check typecheck quality build clean

install:
	uv sync --extra dev

test:
	uv run pytest

coverage:
	uv run pytest --cov=probe_llm_chat --cov-report=term-missing

lint:
	uv run ruff check .

format:
	uv run ruff format .

format-check:
	uv run ruff format --check .

typecheck:
	uv run mypy

quality: format-check lint typecheck test

build:
	rm -rf dist build
	uv build

clean:
	rm -rf build dist .coverage .pytest_cache .mypy_cache .ruff_cache
	find . -type d -name __pycache__ -prune -exec rm -rf {} +

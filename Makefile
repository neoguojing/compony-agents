.PHONY: help uv-check venv install shell lint format test check api-docs build docker-build docker-build-app docker-build-resume-mcp docker-build-litellm clean clean-venv run run-resume-mcp run-worker up down logs

UV ?= uv
PYTHON ?= python3

help:
	@printf "%s\n" "install           Install project and development dependencies" \
		"venv              Create/update the .venv development environment" \
		"shell             Open a shell inside .venv" \
		"lint              Run Ruff checks" \
		"format            Format Python files with Ruff" \
		"test              Run pytest" \
		"check             Run lint and tests" \
		"api-docs          Regenerate docs/api/openapi.json and fastapi.md from the FastAPI app" \
		"build             Build wheel and source distribution" \
		"docker-build      Build app, resume MCP, and LiteLLM images" \
		"docker-build-app  Build the application image" \
		"docker-build-resume-mcp Build the private resume MCP image" \
		"docker-build-litellm Build the LiteLLM image" \
		"run               Start the local API server" \
		"run-resume-mcp    Start the private resume MCP service" \
		"run-worker        Start the durable PostgreSQL task worker" \
		"up / down         Start / stop Docker Compose services" \
		"logs              Follow Docker Compose logs" \
		"clean             Remove build and test artifacts" \
		"clean-venv        Remove the local .venv"

uv-check:
	@command -v "$(UV)" >/dev/null 2>&1 || { echo "uv is required; install it from https://docs.astral.sh/uv/"; exit 1; }

venv: uv-check
	$(UV) sync --locked --extra dev --python "$(PYTHON)"

install: venv

shell: venv
	$(UV) run --locked --extra dev -- $(SHELL)

lint: venv
	$(UV) run --locked --extra dev ruff check .
	$(UV) run --locked --extra dev ruff format --check .

format: venv
	$(UV) run --locked --extra dev ruff check --fix .
	$(UV) run --locked --extra dev ruff format .

test: venv
	$(UV) run --locked --extra dev pytest

check: venv
	$(UV) run --locked --extra dev ruff check .
	$(UV) run --locked --extra dev ruff format --check .
	$(UV) run --locked --extra dev pytest

api-docs: venv
	$(UV) run --locked --extra dev python scripts/gen_api_docs.py

build: venv
	$(UV) run --locked --extra dev python -m build

docker-build:
	docker compose build app resume-mcp litellm

docker-build-app:
	docker compose build app

docker-build-resume-mcp:
	docker compose build resume-mcp

docker-build-litellm:
	docker compose build litellm

run: venv
	$(UV) run --locked --extra dev uvicorn compony_agents.api:app --host 0.0.0.0 --port 8000 --reload

run-resume-mcp: venv
	$(UV) run --locked --extra dev python -m compony_agents.mcp_servers.resumes.server

run-worker: venv
	$(UV) run --locked --extra dev python -m compony_agents.workers.async_tasks

up:
	docker compose up --build

down:
	docker compose down

logs:
	docker compose logs -f

clean:
	rm -rf build dist .pytest_cache .ruff_cache .coverage

clean-venv:
	rm -rf .venv

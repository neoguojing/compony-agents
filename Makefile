.PHONY: help uv-check venv install shell lint format test check api-docs build docker-build docker-build-app docker-build-litellm clean clean-venv run run-resume-mcp run-protocol-server up down logs

UV ?= uv
PYTHON ?= 3.12
PROTOCOL_SERVER ?= resume_pdf_parse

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
		"docker-build      Build app and LiteLLM images (business MCP/protocol share the app image)" \
		"docker-build-app  Build the application image" \
		"docker-build-litellm Build the LiteLLM image" \
		"run               Start the local API server" \
		"run-resume-mcp    Start the resume business MCP server (standalone)" \
		"run-protocol-server Start one business Agent Protocol server (PROTOCOL_SERVER=<module>)" \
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
	docker compose build app litellm

docker-build-app:
	docker compose build app

docker-build-litellm:
	docker compose build litellm

run: venv
	$(UV) run --locked --extra dev uvicorn compony_agents.api:app --host 0.0.0.0 --port 8000 --reload

run-resume-mcp: venv
	$(UV) run --locked --extra dev python -m compony_agents.subagents.resume.mcp.server

run-protocol-server: venv
	$(UV) run --locked --extra dev python -m compony_agents.protocol_server.servers.$(PROTOCOL_SERVER)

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

.PHONY: help uv-check venv install shell lint format test check build docker-build docker-build-app docker-build-mcp docker-build-litellm docker-build-openbot openbot-up openbot-down clean clean-venv run run-mcp up down logs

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
		"build             Build wheel and source distribution" \
		"docker-build      Build app, MCP, and LiteLLM images" \
		"docker-build-app  Build the application image" \
		"docker-build-mcp  Build the MCP server image" \
		"docker-build-litellm Build the LiteLLM image" \
		"docker-build-openbot Build the official OpenBot Docker wrapper" \
		"openbot-up        Start App, LiteLLM and the OpenBot Docker UI" \
		"openbot-down      Stop the OpenBot Docker Compose stack" \
		"run               Start the local API server" \
		"run-mcp           Start the local MCP server" \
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

build: venv
	$(UV) run --locked --extra dev python -m build

docker-build:
	docker compose build app mcp litellm

docker-build-app:
	docker compose build app

docker-build-mcp:
	docker compose build mcp

docker-build-litellm:
	docker compose build litellm

docker-build-openbot:
	docker compose -f compose.yaml -f compose.openbot.yaml build openbot

openbot-up:
	docker compose -f compose.yaml -f compose.openbot.yaml up --build -d

openbot-down:
	docker compose -f compose.yaml -f compose.openbot.yaml down

run: venv
	$(UV) run --locked --extra dev uvicorn compony_agents.api:app --host 0.0.0.0 --port 8000 --reload

run-mcp: venv
	$(UV) run --locked --extra dev python -m compony_agents.mcp_server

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

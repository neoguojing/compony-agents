"""Smoke-test one self-hosted Agent Protocol server (one graph_id per process).

Executes GET /ok -> POST /threads -> POST /threads/{id}/runs -> polls the run to
a terminal state -> prints the assistant result from GET /threads/{id}.

Examples:
    uv run python scripts/smoke_protocol_server.py \
        --url http://localhost:2024 --graph-id resume.pdf_parse \
        --content /var/lib/compony-agents/resumes/cv.pdf

    uv run python scripts/smoke_protocol_server.py \
        --url http://localhost:2025 --graph-id talent.screen \
        --content '{"talent_id": "t-1"}'
"""

from __future__ import annotations

import argparse
import json
import os
import time
import urllib.error
import urllib.request
from typing import Any

DEFAULT_URL = "http://localhost:2024"
DEFAULT_GRAPH_ID = "resume.pdf_parse"
DEFAULT_CONTENT = "/var/lib/compony-agents/resumes/cv.pdf"
TERMINAL_STATUSES = {"success", "error", "cancelled"}


def _request(
    method: str,
    url: str,
    *,
    payload: dict[str, Any] | None = None,
    api_key: str = "",
    timeout: float = 30.0,
) -> Any:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise SystemExit(f"{method} {url} -> HTTP {error.code}: {detail}") from error
    except urllib.error.URLError as error:
        raise SystemExit(f"{method} {url} failed: {error.reason}") from error
    return json.loads(body) if body else None


def _smoke(args: argparse.Namespace) -> None:
    base_url = args.url.rstrip("/")
    api_key = args.api_key or os.getenv("PROTOCOL_API_KEY", "")

    health = _request("GET", f"{base_url}/ok", api_key=api_key)
    if not isinstance(health, dict) or health.get("ok") is not True:
        raise SystemExit(f"Unexpected /ok response: {health!r}")
    print(f"OK {base_url}/ok -> {health}")

    thread = _request("POST", f"{base_url}/threads", api_key=api_key)
    thread_id = thread["thread_id"]
    print(f"OK thread created: {thread_id}")

    run = _request(
        "POST",
        f"{base_url}/threads/{thread_id}/runs",
        api_key=api_key,
        payload={
            "assistant_id": args.graph_id,
            "input": {"messages": [{"role": "user", "content": args.content}]},
        },
    )
    run_id = run["run_id"]
    print(f"OK run submitted: {run_id} (assistant_id={args.graph_id})")

    deadline = time.monotonic() + args.timeout
    last_status = None
    while True:
        run = _request("GET", f"{base_url}/threads/{thread_id}/runs/{run_id}", api_key=api_key)
        status = run["status"]
        if status != last_status:
            print(f"   run {run_id}: {status}")
            last_status = status
        if status in TERMINAL_STATUSES:
            break
        if time.monotonic() >= deadline:
            raise SystemExit(
                f"Timed out after {args.timeout:g}s (run={run_id}, thread={thread_id}). "
                f"Cancel with: curl -X POST {base_url}/threads/{thread_id}/runs/{run_id}/cancel"
            )
        time.sleep(args.interval)

    if run["status"] != "success":
        raise SystemExit(f"Run {run_id} ended with {run['status']}: {run.get('error')}")

    thread = _request("GET", f"{base_url}/threads/{thread_id}", api_key=api_key)
    messages = thread.get("values", {}).get("messages") or thread.get("messages") or []
    if messages:
        print("OK assistant result:")
        print(messages[-1].get("content", ""))
    else:
        print("OK run succeeded (thread has no messages).")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--url", default=DEFAULT_URL, help=f"Server base URL (default: {DEFAULT_URL})"
    )
    parser.add_argument(
        "--graph-id",
        default=DEFAULT_GRAPH_ID,
        help=f"assistant_id hosted by this server (default: {DEFAULT_GRAPH_ID})",
    )
    parser.add_argument(
        "--content",
        default=DEFAULT_CONTENT,
        help=(
            "User message content; plain text is read as file_path by the default "
            f"mapping (default: {DEFAULT_CONTENT})"
        ),
    )
    parser.add_argument(
        "--api-key",
        default="",
        help="Bearer token for PROTOCOL_API_KEY (default: $PROTOCOL_API_KEY)",
    )
    parser.add_argument("--timeout", type=float, default=180.0, help="Run wait timeout in seconds")
    parser.add_argument("--interval", type=float, default=0.5, help="Polling interval in seconds")
    _smoke(parser.parse_args())


if __name__ == "__main__":
    main()

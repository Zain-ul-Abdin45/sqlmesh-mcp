"""Smoke-test a running sqlmesh-mcp container over streamable HTTP.

Uses only the standard library so CI can run it without installing the
package. Exits non-zero if the server rejects a valid token, accepts a
missing one, or fails a read-only tool call against the mounted project.

    python scripts/docker_smoke.py http://127.0.0.1:8000/mcp <token>
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request

PROTOCOL_VERSION = "2025-06-18"


def _post(url: str, token: str | None, message: dict, session_id: str | None = None):
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if session_id:
        headers["mcp-session-id"] = session_id
    request = urllib.request.Request(
        url, data=json.dumps(message).encode("utf-8"), headers=headers, method="POST"
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        body = response.read().decode("utf-8")
        return response.headers.get("mcp-session-id"), _parse(body)


def _parse(body: str) -> dict | None:
    if not body.strip():
        return None
    if body.lstrip().startswith("{"):
        return json.loads(body)
    for line in body.splitlines():
        if line.startswith("data:"):
            return json.loads(line[len("data:"):].strip())
    raise ValueError(f"Unrecognized response body: {body[:200]!r}")


def _wait_until_up(url: str, deadline_seconds: float = 60.0) -> None:
    deadline = time.monotonic() + deadline_seconds
    while True:
        try:
            urllib.request.urlopen(url, timeout=5)
            return
        except urllib.error.HTTPError:
            return
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            if time.monotonic() > deadline:
                raise
            time.sleep(1)


def main(url: str, token: str) -> None:
    _wait_until_up(url)

    initialize = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "docker-smoke", "version": "1"},
        },
    }
    try:
        _post(url, None, initialize)
    except urllib.error.HTTPError as error:
        assert error.code == 401, f"expected 401 without a token, got {error.code}"
    else:
        raise AssertionError("server accepted a request without a bearer token")

    session_id, response = _post(url, token, initialize)
    assert response and "result" in response, response
    _post(url, token, {"jsonrpc": "2.0", "method": "notifications/initialized"}, session_id)

    checks = {
        "list_models": ({}, "sqlmesh_example.full_model"),
        "get_config": ({}, "duckdb"),
        "server_info": ({}, "\"read_only\":true"),
        "resolve_model_table": (
            {"model_name": "sqlmesh_example.full_model"},
            "\"environment_exists\"",
        ),
    }
    for request_id, (tool, (arguments, expected)) in enumerate(checks.items(), start=2):
        _, response = _post(
            url,
            token,
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments},
            },
            session_id,
        )
        result = response["result"]
        text = json.dumps(result)
        assert not result.get("isError"), f"{tool} failed: {text[:500]}"
        # JSON spacing varies between MCP SDK versions, so compare without it.
        compact = text.replace("\\\"", "\"").replace(" ", "")
        assert expected in compact, f"{tool} missing {expected!r}: {text[:500]}"
        print(f"ok  {tool}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])

# Pinned by digest so rebuilds are reproducible; refresh deliberately with
#   docker buildx imagetools inspect python:3.11-slim-bookworm
FROM python:3.15-slim-bookworm@sha256:d774b04182cb28e408cc2857045ca7de23fcd4e813e901ea7c7038c0f43c8017

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /opt/sqlmesh-mcp
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install . \
    && groupadd --system --gid 10001 sqlmeshmcp \
    && useradd --system --uid 10001 --gid sqlmeshmcp --home-dir /var/lib/sqlmesh-mcp \
       --shell /usr/sbin/nologin sqlmeshmcp \
    && mkdir -p /var/lib/sqlmesh-mcp/cache /project \
    && chown -R sqlmeshmcp:sqlmeshmcp /var/lib/sqlmesh-mcp

# The project is mounted at /project, read-only by default. Everything the
# server or SQLMesh writes goes under /var/lib/sqlmesh-mcp instead:
#   - SQLMESH__CACHE_DIR moves SQLMesh's model cache out of <project>/.cache.
#   - Relative DuckDB paths resolve against the working directory, so local
#     DuckDB state lands here too. Mount a volume here to keep it.
#   - dataveil audit and approval records.
ENV MCP_TRANSPORT=streamable-http \
    MCP_HOST=0.0.0.0 \
    MCP_PORT=8000 \
    MCP_PATH=/mcp \
    SQLMESH_PROJECT_PATH=/project \
    SQLMESH__CACHE_DIR=/var/lib/sqlmesh-mcp/cache \
    DATAVEIL_AUDIT_LOG_PATH=/var/lib/sqlmesh-mcp/audit.jsonl \
    DATAVEIL_APPROVALS_PATH=/var/lib/sqlmesh-mcp/approvals.json

WORKDIR /var/lib/sqlmesh-mcp
USER sqlmeshmcp

EXPOSE 8000

# Any HTTP answer (401 without a token is expected) means the server is up.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import os, sys, urllib.error, urllib.request\nurl = f\"http://127.0.0.1:{os.environ.get('MCP_PORT', '8000')}{os.environ.get('MCP_PATH', '/mcp')}\"\ntry:\n    urllib.request.urlopen(url, timeout=4)\nexcept urllib.error.HTTPError:\n    pass\nexcept Exception:\n    sys.exit(1)"]

ENTRYPOINT ["sqlmesh-mcp"]

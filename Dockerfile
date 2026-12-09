# Builds from the public copy (scripts/publish_public_repo.py writes it), which holds vendor/ and data/.
FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md CHANGELOG.md ./
COPY gateway ./gateway
COPY apikeys ./apikeys
RUN pip install --no-cache-dir .

COPY vendor ./vendor
COPY docs ./docs
COPY pages ./pages
COPY data ./data

# The gateway reads its documents, the release data and the graph store code from /app.
ENV GATEWAY_DOCS_DIR=/app BUFFETT_KG_DATA_DIR=/app/data BUFFETT_SERVICE_DIR=/app/vendor/buffett_service \
    MCP_TRANSPORT=http PORT=8080
EXPOSE 8080
CMD ["sh", "-c", "uvicorn gateway.server:get_app --factory --app-dir /app --host 0.0.0.0 --port ${PORT} --no-access-log"]

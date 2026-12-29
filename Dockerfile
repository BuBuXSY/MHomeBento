# Official Docker registry library/python multi-platform index (verified 2026-12-29, linux/amd64 & arm64).
# Update only to an independently verified reviewed digest.
ARG PYTHON_BASE=python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
FROM ${PYTHON_BASE}
ENV PYTHONUNBUFFERED=1 PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
WORKDIR /app
# Explicit application sources only; no credentials, config or build cache.
COPY mhomebento.py mcp_client.py mhome.py private_files.py container_runtime.py /app/
COPY web/index.html web/style.css web/app.js /app/web/
# Numeric non-root fallback. Generated Compose uses the host private file owner's
# numeric UID/GID so only that user can read the persistent bearer files.
USER 10001:10001
EXPOSE 9271
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 CMD ["python","/app/container_runtime.py","health"]
ENTRYPOINT ["python","/app/container_runtime.py","serve"]

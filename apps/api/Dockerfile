FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends git curl && rm -rf /var/lib/apt/lists/*
# Install sem-cli v0.5.5 prebuilt binary. Invoked by absolute path to avoid
# collision with GNU Parallel's `sem` binary (GIT-ADR-019).
RUN curl -fsSL "https://github.com/Ataraxy-Labs/sem/releases/download/v0.5.5/sem-linux-x86_64.tar.gz" \
    | tar -xz -C /usr/local/bin && chmod +x /usr/local/bin/sem
COPY pyproject.toml .
RUN pip install --no-cache-dir .
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini .
COPY docker-entrypoint.sh /docker-entrypoint.sh
RUN chmod +x /docker-entrypoint.sh
EXPOSE 8000
ENTRYPOINT ["/docker-entrypoint.sh"]

# The server and the worker. The checks themselves run in the separate image under analyzer/.
ARG BASE_IMAGE=ubuntu:24.04
FROM docker:29-cli AS docker
FROM ${BASE_IMAGE}
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates git python3 python3-venv && rm -rf /var/lib/apt/lists/*
COPY --from=docker /usr/local/bin/docker /usr/local/bin/docker
WORKDIR /app
COPY pyproject.toml ./
COPY ai_review ./ai_review
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir .
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["ai-review", "server", "--host", "0.0.0.0"]

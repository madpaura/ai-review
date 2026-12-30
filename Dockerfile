# The server and the worker. The checks themselves run in the separate image under analyzer/.
ARG BASE_IMAGE=ubuntu:24.04
# BLOOD_GRAPH=on adds the optional code graph builder written in Blood. It needs GitHub and PyPI at build time.
ARG BLOOD_GRAPH=off
FROM docker:29-cli AS docker

FROM ${BASE_IMAGE} AS blood-off
RUN mkdir /out

FROM ${BASE_IMAGE} AS blood-on
ARG BLOOD_VERSION=0.0.27
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates clang curl libc6-dev python3 && rm -rf /var/lib/apt/lists/*
RUN set -eu; case "$(uname -m)" in \
      x86_64) host=linux-x86_64 sum=cf8ed8424b7a6bf28425c3464ba9f4d4c005bd0a3c424a14df612ece0e28878a ;; \
      aarch64) host=linux-arm64 sum=ad4bcbe4fe12e65ca046b0d20f3ee0da6071c7149c9a466cf1626da9133971a8 ;; \
      *) echo "Blood has no release for $(uname -m)" >&2; exit 1 ;; esac; \
    curl -fsSL -o /tmp/blood.tar.gz "https://github.com/anomalyco/blood/releases/download/v${BLOOD_VERSION}/blood-${BLOOD_VERSION}-${host}.tar.gz"; \
    echo "$sum  /tmp/blood.tar.gz" | sha256sum -c -; mkdir /opt/blood; tar -xzf /tmp/blood.tar.gz -C /opt/blood
COPY graph_blood /src
WORKDIR /src
RUN python3 fetch.py && mkdir /out && BLOOD_CPU=generic /opt/blood/blood build graph.main -o /out/ai-review-graph

FROM blood-${BLOOD_GRAPH} AS blood

FROM ${BASE_IMAGE}
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates git python3 python3-venv && rm -rf /var/lib/apt/lists/*
COPY --from=docker /usr/local/bin/docker /usr/local/bin/docker
COPY --from=blood /out/ /usr/local/bin/
WORKDIR /app
COPY pyproject.toml ./
COPY ai_review ./ai_review
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir .
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["ai-review", "server", "--host", "0.0.0.0"]

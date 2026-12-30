# The sandbox image. Every review runs in a fresh container from this image (or a
# per-project image derived from it) with no network, no secrets and no privileges.
ARG BASE_IMAGE=ubuntu:24.04
FROM ${BASE_IMAGE}
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates git make cmake ninja-build pkg-config \
      gcc g++ clang clang-tidy clang-format cppcheck valgrind shellcheck \
      gcc-arm-none-eabi libnewlib-arm-none-eabi libstdc++-arm-none-eabi-newlib \
      python3 python3-venv nodejs npm \
 && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv /opt/tools && /opt/tools/bin/pip install --no-cache-dir \
      ruff==0.* bandit==1.* semgrep==1.* yamllint==1.* detect-secrets==1.* \
      lizard==1.* hadolint-bin==2.* pyelftools==0.* tree-sitter==0.* tree-sitter-c==0.* tree-sitter-cpp==0.* tree-sitter-javascript==0.* tree-sitter-typescript==0.* pyyaml==6.* pytest pytest-cov gcovr==8.*
RUN npm install -g @biomejs/biome@2
COPY review_analyzer /opt/review/review_analyzer
ENV PATH=/opt/tools/bin:$PATH PYTHONPATH=/opt/review PYTHONDONTWRITEBYTECODE=1 \
    SEMGREP_SEND_METRICS=off SEMGREP_ENABLE_VERSION_CHECK=0 HOME=/tmp
RUN useradd -u 10001 -m sandbox
USER 10001
WORKDIR /tmp
ENTRYPOINT ["/opt/tools/bin/python", "-m", "review_analyzer"]

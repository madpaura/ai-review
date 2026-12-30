# The sandbox image plus what Zephyr needs to build. Used by quality/run.py.
FROM ai-review/analyzer:latest
USER root
RUN apt-get update && apt-get install -y --no-install-recommends device-tree-compiler gperf gcc-multilib file \
 && rm -rf /var/lib/apt/lists/*
RUN /opt/tools/bin/pip install --no-cache-dir west PyYAML pykwalify jsonschema packaging pyelftools anytree intelhex requests tqdm semver
RUN git clone -q --depth 1 https://github.com/zephyrproject-rtos/CMSIS_6 /opt/zephyr-modules/cmsis_6 \
 && rm -rf /opt/zephyr-modules/cmsis_6/.git
ENV ZEPHYR_TOOLCHAIN_VARIANT=gnuarmemb GNUARMEMB_TOOLCHAIN_PATH=/usr
USER 10001

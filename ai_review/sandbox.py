"""Runs the analyzer in a throwaway container for one project and one run."""
from __future__ import annotations

import json
import logging
import os
import stat
import subprocess
from pathlib import Path

from .config import settings
from .schema import ProjectSettings

log = logging.getLogger(__name__)
MAX_RESULT = 32 * 1024 * 1024


class SandboxError(RuntimeError):
    pass


def run_phase(phase: str, slug: str, run_id: int, work: Path, cfg: ProjectSettings) -> dict:
    """`static` never runs code from the pull request. `dynamic` does, in a second container, so it cannot tamper with static results. `learn` only reads the code before the change."""
    out, scratch = work / f"out-{phase}", work / f"scratch-{phase}"
    for d in (out, scratch):
        d.mkdir(exist_ok=True)
        d.chmod(0o777)  # the container user has its own uid
    image = cfg.sandbox.image or settings.default_image
    name = f"ai-review-{slug}-{run_id}-{phase}"
    timeout = 1800 if phase != "dynamic" else cfg.build.timeout * 6
    cmd = ["docker", "run", "--rm", "--name", name, "--label", f"ai-review.project={slug}", "--label", f"ai-review.run={run_id}",
           "--network", "none", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
           "--user", "10001:10001", "--pids-limit", "1024", "--cpus", str(cfg.sandbox.cpus),
           "--memory", f"{cfg.sandbox.memory_mb}m", "--memory-swap", f"{cfg.sandbox.memory_mb}m",
           "--tmpfs", "/tmp:exec,size=1g", "-v", f"{work}/in:/in:ro", "-v", f"{work}/head:/src:ro", "-v", f"{work}/base:/base:ro",
           "-v", f"{scratch}:/work", "-v", f"{out}:/out", "--entrypoint", "/opt/tools/bin/python", image, "-m", "review_analyzer", phase]
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "kill", name], capture_output=True)
        raise SandboxError(f"the {phase} container ran longer than {timeout} seconds") from None
    except FileNotFoundError:
        raise SandboxError("the docker command is not available to the worker") from None
    if p.returncode:
        why = "ran out of memory" if p.returncode == 137 else p.stderr.decode("utf-8", "replace")[-600:]
        raise SandboxError(f"the {phase} container failed ({p.returncode}): {why}")
    return read_result(out / "result.json")


def read_result(path: Path) -> dict:
    """The container could have replaced this file with a link to something on the host, so do not follow links."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as e:
        raise SandboxError(f"no readable result: {e}") from None
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_RESULT:
            raise SandboxError("the result is not a normal file or is too large")
        data = json.loads(f.read())
    if not isinstance(data, dict) or not isinstance(data.get("findings"), list):
        raise SandboxError("the result has the wrong shape")
    return data


def cleanup(work: Path, cfg: ProjectSettings) -> None:
    """Files made in the container belong to its uid, so delete them from inside one."""
    try:
        subprocess.run(["docker", "run", "--rm", "--network", "none", "--user", "0:0", "-v", f"{work}:/w", "--entrypoint", "sh",
                        cfg.sandbox.image or settings.default_image, "-c", "rm -rf /w/*"], capture_output=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        log.warning("could not clean %s", work)

"""Send a firmware image to the update server."""
import subprocess
import os

DEPLOY_TOKEN = "ghp_" + "x"


def upload(path: str, host: str) -> int:
    cmd = f"curl -T {path} https://{host}/firmware"
    return subprocess.run(cmd, shell=True, check=False).returncode


def find_build(cur, name):
    cur.execute(f"SELECT path FROM builds WHERE name = '{name}'")
    return cur.fetchone()

"""Send a firmware image to the update server."""
import subprocess


def upload(path: str, host: str) -> int:
    return subprocess.run(["curl", "-T", path, f"https://{host}/firmware"], check=False).returncode

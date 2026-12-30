"""Plants known defects in Zephyr, reviews them with the real sandbox, and prints what was found and what was missed.

    git clone --depth 1 -b v4.3.0 https://github.com/zephyrproject-rtos/zephyr /tmp/zephyr
    docker build -t ai-review/analyzer analyzer && docker build -t ai-review/zephyr quality/zephyr
    python quality/run.py /tmp/zephyr            # or: python quality/run.py /tmp/zephyr races dma
    python quality/run.py other                  # small firmwares for FreeRTOS, CMSIS-RTOS2, ThreadX, RT-Thread and bare metal

No model is used here: these are the checks that run without one. For the model, see quality/README.md.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE.parent / "tests")]
os.environ |= {"AI_REVIEW_DATA_DIR": tempfile.mkdtemp(prefix="ai-review-quality-"), "AI_REVIEW_SECRET_KEY": "x", "AI_REVIEW_ADMIN_PASSWORD": "test-password", "AI_REVIEW_SECURE_COOKIES": "0"}

import cases  # noqa: E402
import other_cases  # noqa: E402
from zephyr_cases import GROUPS  # noqa: E402

from ai_review import pipeline, sandbox  # noqa: E402
from ai_review.schema import ProjectSettings  # noqa: E402

LIVE = "ai-review/quality"


def image(base: str) -> str:
    """The image with the analyzer as it is in this checkout, so a change can be measured without a full build."""
    subprocess.run(["docker", "build", "-q", "-t", LIVE, "-f", "-", str(HERE.parent / "analyzer")], check=True, capture_output=True,
                   input=f"FROM {base}\nCOPY review_analyzer /opt/review/review_analyzer\n".encode())
    return LIVE


def review(base: Path, work: Path, group: str, img: str) -> dict:
    g = GROUPS[group]
    started = time.time()
    (work / "in").mkdir(parents=True)
    for path, text in g.get("before", {}).items():
        base = work / "start"
        (base / path).parent.mkdir(parents=True, exist_ok=True)
        (base / path).write_text(text)
    cases.copy(base, work / "base")
    marks = cases.edit(cases.copy(base, work / "head"), g["steps"])
    cfg = ProjectSettings.model_validate({**{k: v for k, v in g.get("settings", {}).items() if k != "gate"}, "sandbox": {"image": img, "memory_mb": 4096}})
    lines = cases.changed(work / "base", work / "head", list(dict.fromkeys(s[0] for s in g["steps"])))
    (work / "in/config.json").write_text(json.dumps({"changed": lines, "custom": [], **{k: getattr(cfg, k).model_dump() for k in ("checks", "build", "embedded", "firmware")}}))
    try:
        res = sandbox.run_phase(g.get("phase", "static"), "quality", abs(hash(group)) % 10 ** 6, work, cfg)
    finally:
        sandbox.cleanup(work, cfg)
    found = pipeline.merge(pipeline.tidy([pipeline.clip(f) for f in res["findings"]]))
    return {"group": group, "marks": marks, "found": found, "tools": res["tools"], "seconds": time.time() - started, **cases.score(g["want"], marks, found)}


def whole(zephyr: Path, work: Path, group: str, img: str) -> dict:
    """The checks around a pull request, from the webhook to the comments. The Git host and osv.dev are simulated, and no model is used."""
    from lab import Lab, sh

    g, started = GROUPS[group], time.time()
    src, bare = work / "src", work / "git/acme/firmware.git"
    bare.parent.mkdir(parents=True)
    cases.copy(zephyr, src)
    shutil.rmtree(src / ".git", ignore_errors=True)
    for cmd in ("init -q -b main", "add -Af", "commit -qm base", f"checkout -qb {g['branch']}"):
        sh("git", *cmd.split(), cwd=src)
    marks = cases.edit(src, g["steps"])
    sh("git", "commit", "-qam", "change", cwd=src)
    sh("git", "clone", "-q", "--bare", str(src), str(bare), cwd=work)
    with Lab(work, bare, img, {**g["settings"], "review": {"ai": False}}) as lab:
        r = lab.review(sh("git", "rev-parse", "HEAD", cwd=src), g["title"], g["branch"])
    print(f"\n{r['comments']} comments on lines, statuses {r['statuses']}")
    return {"group": group, "marks": marks, "found": r["found"], "tools": r["tools"], "seconds": time.time() - started, **cases.score(g["want"], marks, r["found"])}


def show(r: dict) -> None:
    want = GROUPS[r["group"]]["want"]
    print(f"\n{r['group']}: {len(want) - len(r['missed'])} of {len(want)} found, {r['seconds']:.0f} s")
    for t in r["tools"]:
        if t["status"] in ("failed", "timeout"):
            print(f"  tool {t['name']} {t['status']}: {t['detail'][-300:].strip()}")
    for n, (_, what) in want.items():
        hit = r["hits"].get(n)
        print(f"  {'found ' if hit else 'MISSED'} {what}" + (f"  [{hit[0]['tool']}/{hit[0]['rule']}, {hit[0]['severity']}]" if hit else ""))
    for f in r["wrong"]:
        print(f"  FALSE ALARM {f['tool']}/{f['rule']} {f['path']}:{f['line']} {f['message'][:140]}")
    for f in r["extra"]:
        print(f"  also said ({f['severity']}) {f['tool']}/{f['rule']} {f['path']}:{f['line']} {f['message'][:140]}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("zephyr", type=Path)
    ap.add_argument("groups", nargs="*", help=", ".join(GROUPS))
    ap.add_argument("--image", default="ai-review/zephyr")
    ap.add_argument("--jobs", type=int, default=2)
    a = ap.parse_args()
    img = image(a.image)
    other = str(a.zephyr) == "other"
    names = a.groups or list(other_cases.GROUPS if other else GROUPS)
    GROUPS.update(other_cases.GROUPS)
    total = missed = 0
    with tempfile.TemporaryDirectory(dir=None if other else a.zephyr.resolve().parent) as tmp, ThreadPoolExecutor(a.jobs) as ex:  # same disk, so that hard links work
        for r in ex.map(lambda n: (whole if n == "whole" else review)(a.zephyr.resolve(), Path(tmp) / n.replace(" ", "-"), n, img), names):
            show(r)
            total += len(GROUPS[r["group"]]["want"])
            missed += len(r["missed"]) + len(r["wrong"])
    print(f"\n{total - missed} of {total} found, no false alarm on the correct look-alikes" if not missed else f"\n{missed} problems in {total} defects")
    return bool(missed)


if __name__ == "__main__":
    sys.exit(main())

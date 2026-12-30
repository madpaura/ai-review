"""Puts real, already fixed Zephyr bugs back, one pull request for each, and shows what the review says about them.

This measures the review with your model, which the planted defects in run.py do not. It costs model calls: one review for each bug.

    git clone --shallow-since=2025-10-15 https://github.com/zephyrproject-rtos/zephyr /tmp/zephyr-history
    ANTHROPIC_API_KEY=... python quality/real_bugs.py /tmp/zephyr-history --count 5
    QUALITY_LLM_URL=http://10.0.0.5:8000/v1 QUALITY_LLM_MODEL=my-model python quality/real_bugs.py /tmp/zephyr-history

A person has to judge the result: compare each comment with the title of the fix.
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

import run  # noqa: F401  sets the environment for the temporary installation
from lab import Lab, sh

# Fixes from Zephyr's history, October to December 2025. The first list shaped the checks in guards.py. The others did not, apart from the five marked *.
SEEN = ["0719c9eca", "9e6256e85", "0d6e4040f", "d660d38fc", "27c245a44", "1b0950035", "ae5b69c11", "861924862", "4571485e1", "a7f3c1b5e", "3ae4dfe49", "533ef5815", "5c62e60d6", "c28d77943", "8e7599af3"]
MEMORY = ["4bb1c676c*", "110c61bfe", "f3e72b094", "a08c691e0", "7e90e45b7", "8d1da57d5*", "ec970a635", "d7074f274", "2df6c368b", "69bfd434e", "627aeb84f*", "42eff40bd", "bca090958", "2c62291d2", "82f419de7*", "e515c414a", "188c93ec6", "dabe81566*", "be62ee205", "bc8eb83c3"]
OTHER = ["6a4af2486", "7fe33a5d5", "bdb64d1bb", "7549d5155", "2b1ea37ef", "f4522490b", "f8c0da344", "e4ecd4b29", "577f60dcd", "299e067f8", "4b2cbe8d4", "73315dd73", "075cbe67a", "bf0e0b3ca", "4eeb8fa95", "70e45b703", "c0d151989", "b38054bba", "0594a1872", "98e0ddecc"]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("zephyr", type=Path, help="a clone with history")
    ap.add_argument("fixes", nargs="*", help="commits that fixed a bug; without them, a list from this file")
    ap.add_argument("--count", type=int, default=10)
    ap.add_argument("--image", default="ai-review/zephyr")
    ap.add_argument("--no-model", action="store_true", help="only the checks that need no model")
    a = ap.parse_args()
    if not a.no_model and not os.environ.get("QUALITY_LLM_URL") and not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("Set ANTHROPIC_API_KEY, or QUALITY_LLM_URL and QUALITY_LLM_MODEL. Or use --no-model.")
    fixes = a.fixes or [c.rstrip("*") for c in (*MEMORY, *OTHER, *SEEN)][: a.count]
    with tempfile.TemporaryDirectory(dir=a.zephyr.resolve().parent) as tmp:
        bare = Path(tmp) / "git/acme/firmware.git"
        bare.parent.mkdir(parents=True)
        sh("git", "init", "-q", "--bare", "-b", "main", str(bare), cwd=Path(tmp))
        objects = sh("git", "rev-parse", "--path-format=absolute", "--git-path", "objects", cwd=a.zephyr)
        (bare / "objects/info/alternates").write_text(objects + "\n")  # borrow them, without the marks of a shallow clone
        spot = 0
        with Lab(Path(tmp), bare, run.image(a.image), {"review": {"ai": not a.no_model}}) as lab:
            for c in fixes:
                title = sh("git", "log", "-1", "--format=%s", c, cwd=a.zephyr)
                fixed, broken = (sh("git", "rev-parse", f"{c}{x}^{{tree}}", cwd=a.zephyr) for x in ("", "~1"))
                base = sh("git", "commit-tree", fixed, "-m", "Base", cwd=bare)
                head = sh("git", "commit-tree", broken, "-p", base, "-m", "Rework", cwd=bare)
                sh("git", "update-ref", "refs/heads/main", base, cwd=bare)
                r = lab.review(head, "Rework " + title.split(":")[0])  # the title must not give the bug away
                loud = [f for f in r["found"] if f["severity"] != "info"]
                spot += bool(loud)
                print(f"\n{c} {title}\n  {r['seconds']:.0f} s, model {'used' if r['ai'] else 'not used'}" + "".join(f"\n  note: {n}" for n in r["notes"]), flush=True)
                for f in loud:
                    print(f"  {f['severity']} {f['tool']}/{f['rule']} {f['path']}:{f['line']} {' '.join(f['message'].split())[:300]}", flush=True)
        print(f"\nThe review commented on {spot} of {len(fixes)}. Compare the comments with the titles to see which name the bug.")


if __name__ == "__main__":
    main()

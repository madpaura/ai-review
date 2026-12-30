"""python -m review_analyzer static|dynamic|learn

/in/config.json  settings and changed lines (read-only)
/src, /base      the two checkouts (read-only)
/work            scratch space for builds
/out/result.json what this program writes
"""
import json
import sys
import time
import traceback
from pathlib import Path

from .common import Ctx, dump


def main() -> None:
    phase = sys.argv[1]
    config = json.loads(Path("/in/config.json").read_text())
    if phase == "learn":  # what style does the existing code follow
        from .style import learn
        ctx = Ctx(Path("/src"), config, {})
        Path("/out/result.json").write_text(json.dumps({"style": learn(ctx), **dump(ctx)}))
        return
    if phase == "static":
        from .static import CHECKS
        ctx = Ctx(Path("/src"), config, config["changed"], base=Path("/base") if Path("/base").is_dir() else None)
        for group, tools in CHECKS.items():
            on = config.get("checks", {}).get(group, True)
            if on in (False, "off"):
                continue
            for tool in tools:
                t = time.time()
                try:
                    note = tool(ctx) or ""
                    status = "failed" if note.startswith("error") else "skipped" if note and not note.startswith("ok") else "ok"
                except Exception:  # one broken tool must not lose the others' results
                    note, status = traceback.format_exc()[-1500:], "failed"
                ctx.tools.append({"name": tool.__name__.replace("_", "-"), "status": status, "detail": note, "seconds": round(time.time() - t, 1)})
    else:
        from .dynamic import copy, execute
        root = copy(Path("/src"), Path("/work/head"))
        base = copy(Path("/base"), Path("/work/base")) if Path("/base").is_dir() and config.get("embedded", {}).get("enabled") else None
        ctx = Ctx(root, config, config["changed"])
        try:
            execute(ctx, base)
        except Exception:
            ctx.tools.append({"name": "dynamic", "status": "failed", "detail": traceback.format_exc()[-1500:]})
    # Keep what is on changed lines, plus results that are not tied to a line.
    kept, old = [], 0
    for f in ctx.findings:
        if f.always or (f.path and ctx.touches(f.path, f.line, f.end_line)):
            kept.append(f)
        else:
            old += 1
    ctx.findings = kept
    ctx.metrics["outside_change"] = old
    Path("/out/result.json").write_text(json.dumps(dump(ctx)))


main()

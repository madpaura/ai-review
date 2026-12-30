"""Checks that only read the code. Nothing from the pull request is executed here."""
from __future__ import annotations

import csv
import json
import re
import shlex
import shutil
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from . import style
from .common import Ctx, Finding, format_findings, loads, run
from .dma import dma_safety
from .flow import call_context
from .guards import guards
from .heap import heap_paths
from .races import data_races

C_EXT = (".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp")
JS_EXT = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".css")
RULES = Path(__file__).parent / "rules"


def apply_ruff_fix(lines: list[str], edits: list[dict]) -> tuple[int, int, str] | None:
    """Apply ruff's edits to whole lines and return (start, end, replacement)."""
    if not edits:
        return None
    start = min(e["location"]["row"] for e in edits)
    end = max(e["end_location"]["row"] for e in edits)
    if end > len(lines):
        return None
    text = "\n".join(lines[start - 1:end])
    offs = [0]
    for ln in lines[start - 1:end]:
        offs.append(offs[-1] + len(ln) + 1)
    for e in sorted(edits, key=lambda e: (e["location"]["row"], e["location"]["column"]), reverse=True):
        s = offs[e["location"]["row"] - start] + e["location"]["column"] - 1
        t = offs[e["end_location"]["row"] - start] + e["end_location"]["column"] - 1
        text = text[:s] + (e["content"] or "") + text[t:]
    old, new = lines[start - 1:end], text.split("\n")
    while old and new and old[-1] == new[-1]:  # keep only the lines that really change
        old.pop(); new.pop(); end -= 1
    while old and new and old[0] == new[0]:
        old.pop(0); new.pop(0); start += 1
    return (start, end, "\n".join(new)) if old else None


def ruff(ctx: Ctx):
    files = ctx.files(".py")
    if not files:
        return "no Python changes"
    look = style.resolve(ctx, "python")
    team = style.ruff_args(look) if look.source == "team" else []  # its own ruff.toml says which rules it wants
    r = run(["ruff", "check", "--output-format", "json", "--no-cache", *(team or ["--extend-select", "B,C4,SIM,PERF"]),
             "--", *files], ctx.root)
    for i in loads(r.out, []):
        path = ctx.rel(i["filename"])
        f = Finding("ruff", i.get("code") or "syntax", "lint", "low", i["message"], path,
                    i["location"]["row"], i["end_location"]["row"])
        if not i.get("code") or f.rule in ("F821", "F823", "E999", "invalid-syntax"):
            f.severity = "high"
        elif f.rule.startswith("B"):
            f.severity = "medium"
        fix = i.get("fix") or {}
        if fix:
            f.fix = fix.get("message") or ""
            if fix.get("applicability") == "safe":
                lines = (ctx.root / path).read_text("utf-8", "replace").splitlines()
                done = apply_ruff_fix(lines, fix.get("edits", []))
                # Only offer it when it lands on lines the reviewer can see.
                if done and all(ctx.touches(path, n) for n in range(done[0], done[1] + 1)):
                    f.line, f.end_line, f.suggestion = done
        ctx.add(f)
    if look.formats:
        args = shlex.join(style.ruff_args(look))
        for p in files:
            r = run(f"ruff format --no-cache {args} --stdin-filename {_q(p)} - < {_q(p)}", ctx.root, shell=True)
            if r.code == 0:
                format_findings(ctx, p, r.out, "ruff-format", look.weight)
            elif look.source == "team" and "onfig" in r.err:
                return "error: the team's formatter configuration does not work: " + r.err[-300:]


def _q(s: str) -> str:
    return shlex.quote("./" + s)


def bandit(ctx: Ctx):
    files = [f for f in ctx.files(".py") if not re.search(r"(^|/)(tests?/|test_|conftest)", f)]
    if not files:
        return "no Python changes"
    r = run(["bandit", "-q", "-f", "json", *("./" + f for f in files)], ctx.root)
    for i in loads(r.out, {}).get("results", []):
        ctx.add(Finding("bandit", i["test_id"], "security", {"HIGH": "high", "MEDIUM": "medium"}.get(i["issue_severity"], "low"),
                        i["issue_text"], i["filename"], i["line_number"]))


def biome(ctx: Ctx):
    files = ctx.files(*JS_EXT)
    if not files:
        return "no JavaScript or TypeScript changes"
    look = style.resolve(ctx, "javascript")
    team = style.biome_args(look)[:1] if look.source == "team" else []
    r = run(["biome", "lint", *team, "--reporter=sarif", "--max-diagnostics=500", "--no-errors-on-unmatched",
             *("./" + f for f in files)], ctx.root)
    sarif(ctx, loads(r.out, {}), "biome", "lint")
    if look.formats:
        args = shlex.join(style.biome_args(look))
        for p in files:
            if look.source == "learned" and p.endswith(".css"):
                continue  # learned from scripts alone
            r = run(f"biome format {args} --stdin-file-path={_q(p)} < {_q(p)}", ctx.root, shell=True)
            if r.code == 0:
                format_findings(ctx, p, r.out, "biome-format", look.weight)
            elif look.source == "team" and "onfig" in r.err:
                return "error: the team's formatter configuration does not work: " + r.err[-300:]


def shellcheck(ctx: Ctx):
    files = ctx.files(".sh", ".bash")
    if not files:
        return "no shell changes"
    r = run(["shellcheck", "-f", "json1", *("./" + f for f in files)], ctx.root)
    for i in loads(r.out, {}).get("comments", []):
        ctx.add(Finding("shellcheck", f"SC{i['code']}", "lint", {"error": "high", "warning": "medium"}.get(i["level"], "low"),
                        i["message"], i["file"], i["line"], i["endLine"]))


def hadolint(ctx: Ctx):
    files = [p for p in sorted(ctx.changed) if ctx.real(p) and re.search(r"(^|/)(Dockerfile[^/]*|[^/]+\.Dockerfile)$", p)]
    if not files:
        return "no Dockerfile changes"
    r = run(["hadolint", "-f", "json", *("./" + f for f in files)], ctx.root)
    for i in loads(r.out, []):
        ctx.add(Finding("hadolint", i["code"], "lint", {"error": "medium", "warning": "low"}.get(i["level"], "info"),
                        i["message"], i["file"], i["line"]))


def yamllint(ctx: Ctx):
    files = ctx.files(".yml", ".yaml")
    if not files:
        return "no YAML changes"
    r = run(["yamllint", "-d", "{extends: relaxed, rules: {line-length: disable}}", "-f", "parsable", *("./" + f for f in files)], ctx.root)
    for m in re.finditer(r"^(.+?):(\d+):\d+: \[(\w+)\] (.+?)(?: \((\S+)\))?$", r.out, re.M):
        ctx.add(Finding("yamllint", m[5] or "syntax", "lint", "high" if not m[5] or "syntax" in m[4] else "info", m[4], m[1], int(m[2])))


LOGIC = {"unsignedPositive", "unsignedLessThanZero", "clarifyCondition", "clarifyCalculation"}  # style to cppcheck, but mostly a condition that never does what it says
CPPCHECK_MEMORY = re.compile(r"leak|alloc|dealloc|uninit|nullPointer|bounds|bufferAccess|doubleFree|autoVariables|returnDangling|danglingLifetime|useAfter", re.I)


def cppcheck(ctx: Ctx):
    files = ctx.files(*C_EXT)
    if not files:
        return "no C or C++ changes"
    cfg = ctx.config.get("checks", {})
    cmd = ["cppcheck", "--enable=warning,performance,portability,style", "--inconclusive", "--inline-suppr",
           "--xml", "--quiet", "--suppress=missingInclude*", "--suppress=unknownMacro", "--suppress=unusedStructMember", "--suppress=unmatchedSuppression",
           "--max-configs=8", f"--library={RULES / 'alloc.cfg'}", *own_allocators(ctx), *(f"-I{d}" for d in include_dirs(ctx))]
    if cfg.get("misra"):
        cmd.append("--addon=misra")
    r = run([*cmd, *files], ctx.root, 600)
    try:
        root = ET.fromstring(r.err)
    except ET.ParseError:
        return "error: " + (r.err or r.out)[-300:]
    for e in root.iter("error"):
        locs = e.findall("location")
        rule = e.get("id", "")
        if not locs or rule in ("syntaxError", "preprocessorErrorDirective", "normalCheckLevelMaxBranches", "toomanyconfigs", "checkersReport"):
            continue
        said = " ".join(x.get("info") or "" for x in locs)
        if rule == "uninitvar" and "->" in (e.findtext("symbol") or "") and "assigned value is <Uninit>" in said:
            continue  # a view into a buffer that some unknown function filled
        misra = rule.startswith("misra")
        memory = bool(CPPCHECK_MEMORY.search(rule))
        sev = "medium" if rule in LOGIC else {"error": "high", "warning": "medium"}.get(e.get("severity"), "low")
        if misra:
            sev = "low"
        ctx.add(Finding("cppcheck", rule, "memory" if memory else ("embedded" if misra else "static"), sev,
                        e.get("verbose") or e.get("msg") or rule, locs[0].get("file"), int(locs[0].get("line", 0))))


def include_dirs(ctx: Ctx) -> list[str]:
    given = ctx.config.get("build", {}).get("include_dirs") or []
    if given:
        return given
    dirs = {str(h.parent.relative_to(ctx.root)) for h in ctx.root.rglob("*.h") if ".git" not in h.parts}
    return sorted(dirs, key=lambda d: (d.count("/"), d))[:60]


def own_allocators(ctx: Ctx) -> list[str]:
    """Teach cppcheck the project's own pairs, one `allocate free` per line."""
    pairs = [x.replace(",", " ").split()[:2] for x in ctx.config.get("checks", {}).get("allocators") or []]
    pairs = [x for x in pairs if len(x) == 2 and all(re.fullmatch(r"\w+", n) for n in x)]
    if not pairs:
        return []
    f = Path(tempfile.mkdtemp()) / "own.cfg"
    f.write_text('<?xml version="1.0"?>\n<def format="2">' + "".join(f'<memory><alloc init="false" buffer-size="malloc">{a}</alloc><dealloc>{b}</dealloc></memory>' for a, b in pairs) + "</def>")
    return [f"--library={f}"]


TIDY_CHECKS = ("--checks=-*,clang-analyzer-*,bugprone-*,cert-*,performance-*,concurrency-*,-bugprone-easily-swappable-parameters,-bugprone-reserved-identifier,-cert-dcl37-c,-cert-dcl51-cpp,"
               "-performance-no-int-to-ptr,-clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling,-clang-analyzer-optin.performance.Padding")
TASTE = {"bugprone-branch-clone", "bugprone-macro-parentheses", "bugprone-narrowing-conversions", "bugprone-implicit-widening-of-multiplication-result"}
TIDY_NOTE = re.compile(r"^(/?[^:\n]+):(\d+):\d+: (warning|error): (.+?) \[([^\]]+)\]$", re.M)


def tidy_cmd(ctx: Ctx) -> list[str]:
    return ["clang-tidy", "--quiet", *([] if (ctx.root / ".clang-tidy").is_file() else [TIDY_CHECKS])]


def line_of(ctx: Ctx, path: str, n: int) -> str:
    try:
        return (ctx.root / path).read_text("utf-8", "replace").splitlines()[n - 1]
    except (OSError, IndexError):
        return ""


def tidy_findings(ctx: Ctx, out: str) -> None:
    seen = set()
    broken = {m[1] for m in TIDY_NOTE.finditer(out) if m[3] == "error"}
    for m in TIDY_NOTE.finditer(out):
        rule = m[5].split(",")[0]
        if rule.startswith("clang-diagnostic") or (m[1], m[2], rule) in seen:
            continue
        if m[1] in broken and rule in ("bugprone-branch-clone", "bugprone-suspicious-semicolon"):
            continue  # statements that clang could not read look empty, and so alike
        if rule == "bugprone-branch-clone" and not re.search(r"\?|\b(if|else|switch|case|default)\b", line_of(ctx, m[1], int(m[2]))):
            continue  # the branches are inside a macro
        seen.add((m[1], m[2], rule))
        memory = re.search(r"Malloc|NewDelete|NullDeref|StackAddress|uninitialized|cstring|leak", rule, re.I)
        sev = "high" if rule.startswith("clang-analyzer") and memory else "medium" if rule.startswith(("clang-analyzer", "bugprone")) and rule not in TASTE else "low"
        ctx.add(Finding("clang-tidy", rule, "memory" if memory else "static", sev, m[4], m[1], int(m[2])))


def clang_tidy(ctx: Ctx):
    files = [f for f in ctx.files(*C_EXT) if not f.endswith((".h", ".hh", ".hpp"))]
    if not files:
        return "no C or C++ source changes"
    db = next((d for d in ("", "build") if (ctx.root / d / "compile_commands.json").is_file()), None)
    if db is not None:
        r = run([*tidy_cmd(ctx), "-p", str(ctx.root / db), *files], ctx.root, 900)
    else:
        flags = [*(f"-I{d}" for d in include_dirs(ctx)), *(ctx.config.get("build", {}).get("defines") or [])]
        stubs = Path(tempfile.mkdtemp())
        for _ in range(12):  # a header that only the build makes ends the reading of a file, so put an empty one in its place
            r = run([*tidy_cmd(ctx), *files, "--", *flags, "-ferror-limit=0", f"-idirafter{stubs}"], ctx.root, 900)
            lost = {m for m in re.findall(r"error: '([\w./+-]+)' file not found", r.out) if ".." not in m.split("/") and not m.startswith("/")}
            new = [stubs / m for m in lost if not (stubs / m).exists()]
            for h in new:
                h.parent.mkdir(parents=True, exist_ok=True)
                h.write_text("")
            if not new:
                break
    tidy_findings(ctx, r.out)
    broken = {ctx.rel(m[1]) for m in TIDY_NOTE.finditer(r.out) if m[3] == "error"} | {f for f in files if re.search(rf"Error while processing \S*{re.escape(f)}", r.out + r.err)}
    if broken:
        return (f"ok: {len(broken)} of {len(files)} files need the build's settings to compile, so clang followed no paths through them here. "
                "Set a build command that writes compile_commands.json to have them checked in full")


def tidy_after_build(ctx: Ctx) -> None:
    """With the flags and generated headers of a real build, clang can also follow every path through the code."""
    files = [f for f in ctx.files(*C_EXT) if not f.endswith((".h", ".hh", ".hpp"))]
    found = sorted((p for p in ctx.root.glob("**/compile_commands.json") if not p.is_symlink()), key=lambda p: -p.stat().st_mtime) if files else []
    rows: dict[str, dict] = {}
    for db in found[:4]:
        for e in loads(db.read_text("utf-8", "replace"), []):
            path = ctx.rel(str(Path(e.get("directory", "")) / e.get("file", "")))
            if path in files and path not in rows:
                args = e.get("arguments") or shlex.split(e.get("command", ""))
                rows[path] = {"directory": e["directory"], "file": str(ctx.root / path), "arguments": args}
    if not rows:
        if files and found:
            ctx.tools.append({"name": "clang-tidy (build)", "status": "skipped", "detail": "the build does not compile the changed files"})
        return
    out = Path(tempfile.mkdtemp())
    for e in rows.values():
        e["arguments"] = for_clang(e["arguments"], e["directory"])
    (out / "compile_commands.json").write_text(json.dumps(list(rows.values())))
    own = f"--extra-arg-before=-include{RULES / 'alloc.h'}"
    r = run([*tidy_cmd(ctx), "-p", str(out), own, "--extra-arg=-Wno-everything",
             *(e["file"] for e in rows.values())], ctx.root, 900)
    tidy_findings(ctx, r.out)
    bad = sorted({ctx.rel(m[1]) for m in TIDY_NOTE.finditer(r.out) if m[3] == "error"})
    ctx.tools.append({"name": "clang-tidy (build)", "status": "ok", "detail": f"{len(rows)} of {len(files)} changed files are in the build" + (f"; errors in {', '.join(bad[:5])}" if bad else "")})


def for_clang(args: list[str], cwd: str) -> list[str]:
    """GCC's command line without what clang does not know, and with GCC's own include folders."""
    cc = Path(args[0]).name
    if cc == "ccache" and len(args) > 1:
        args = args[1:]
        cc = Path(args[0]).name
    if "clang" in cc:
        return args
    target = re.fullmatch(r"(.+?)-(gcc|g\+\+|cc|c\+\+)(-[\d.]+)?", cc)
    out = ["clang++" if "++" in cc else "clang", *([f"--target={target[1]}"] if target and shutil.which(args[0]) and not target[1].startswith("x86_64") else [])]
    if target:
        multi = [a for a in args if a.startswith(("-m", "-specs", "--specs"))]
        r = run([args[0], *multi, "-E", "-v", "-x", "c", "/dev/null"], Path("/"), 30)
        m = re.search(r"#include <\.\.\.> search starts here:\n(.*?)End of search list", r.err, re.S)
        out += [x for d in (m[1].split() if m else []) if "lib/gcc" not in d for x in ("-isystem", d)]
    rest = [a for a in args[1:] if not a.startswith(("-specs", "--specs", "-fcallgraph-info"))]
    for _ in range(4):
        r = run([*out, *rest, "-fsyntax-only", "-Wno-everything"], Path(cwd), 60)
        no = set(re.findall(r"(?:unknown argument|unsupported option|unsupported argument)[^']*'([^']+)'", r.err))
        if not no:
            break
        rest = [a for a in rest if not any(a == x or a.startswith(x + "=") or a.endswith("=" + x) for x in no)]
    return out + rest


def clang_format(ctx: Ctx):
    looks = {k: (style.resolve(ctx, k), files) for k, files in style.by_lang(ctx, "c", "cpp").items()}
    if not looks:
        return "no C or C++ changes"
    if not any(look.formats for look, _ in looks.values()):
        return "no .clang-format, and the existing code follows no layout that clang-format can keep"
    for look, files in looks.values():
        if not look.formats:
            continue
        args = style.clang_args(ctx, look, files[0])
        for p in files:
            r = run(["clang-format", *args, "./" + p], ctx.root)
            if r.code == 0:
                format_findings(ctx, p, r.out, "clang-format", look.weight)
            elif look.source == "team":
                return "error: the team's formatter configuration does not work: " + r.err[-300:]


def semgrep(ctx: Ctx):
    files = [p for p in sorted(ctx.changed) if ctx.real(p)]
    if not files:
        return "no files"
    own = ctx.root / ".semgrep"
    # Separately, since one mistake in a project's rules would stop ours too.
    problems = [e for cfg in [RULES, *([own] if own.is_dir() else [])] if (e := semgrep_with(ctx, cfg, files))]
    return "; ".join(problems) or None


def semgrep_with(ctx: Ctx, cfg: Path, files: list[str]) -> str | None:
    r = run(["semgrep", "scan", "--json", "--quiet", "--metrics=off", "--disable-version-check", "--no-git-ignore",
             "--config", str(cfg), *files], ctx.root, 600)
    data = loads(r.out, None)
    fatal = [e for e in (data or {}).get("errors", []) if e.get("level") == "error" and not e.get("path")]
    if data is None or fatal:
        return "error: " + (fatal[0].get("long_msg") or fatal[0].get("message", "") if fatal else (r.err or r.out)[-300:])
    lines: dict[str, list[str]] = {}
    for i in data["results"]:
        ex = i["extra"]
        meta = ex.get("metadata", {})
        f = Finding("semgrep", i["check_id"].split(".")[-1], meta.get("category", "security"),
                    meta.get("severity") or {"ERROR": "high", "WARNING": "medium"}.get(ex["severity"], "low"),
                    ex["message"].strip(), i["path"], i["start"]["line"], i["end"]["line"], fix=meta.get("fix", ""))
        if ex.get("fix"):
            src = lines.setdefault(i["path"], (ctx.root / i["path"]).read_text("utf-8", "replace").splitlines())
            head = src[f.line - 1][: i["start"]["col"] - 1]
            tail = src[f.end_line - 1][i["end"]["col"] - 1:]
            f.suggestion = head + ex["fix"] + tail
        ctx.add(f)
    return None


def secrets(ctx: Ctx):
    files = [p for p in sorted(ctx.changed) if ctx.real(p) and not re.search(r"(package-lock\.json|\.lock|\.svg|\.min\.js)$", p)]
    if not files:
        return "no files"
    r = run(["detect-secrets", "scan", "--all-files", *files], ctx.root)
    for path, items in loads(r.out, {}).get("results", {}).items():
        for i in items:
            weak = i["type"] in ("Secret Keyword", "Hex High Entropy String", "Base64 High Entropy String")
            if weak and re.search(r"\b(revision|rev|sha\d*|commit|digest|checksum|integrity)\b[\"']?\s*[:=]", line_of(ctx, path, i["line_number"]), re.I):
                continue  # a pinned version, not a secret
            # Never echo the value: the comment would leak it a second time.
            ctx.add(Finding("detect-secrets", i["type"].lower().replace(" ", "-"), "security", "medium" if weak else "critical",
                            f"Possible committed credential ({i['type']}).", path, i["line_number"],
                            fix="Remove it from the code, load it from a secret store, and rotate it: it stays in git history."))


def complexity(ctx: Ctx):
    files = ctx.files(*C_EXT, ".py", ".js", ".ts", ".go", ".java", ".rs", ".cs", ".rb", ".php", ".swift")
    if not files:
        return "no supported source changes"
    limit = int(ctx.config.get("checks", {}).get("max_complexity", 15))
    r = run(["lizard", "--csv", *("./" + f for f in files)], ctx.root)
    before: dict[tuple[str, str], int] = {}
    if ctx.base is not None and (old := [f for f in files if (ctx.base / f).is_file() and not (ctx.base / f).is_symlink()]):
        for row in csv.reader(run(["lizard", "--csv", *("./" + f for f in old)], ctx.base).out.splitlines()):
            if len(row) >= 11:
                before[ctx.rel(row[6]), row[7]] = int(row[1])
    worst = 0
    for row in csv.reader(r.out.splitlines()):
        if len(row) < 11:
            continue
        nloc, ccn, path, name, start, end = int(row[0]), int(row[1]), ctx.rel(row[6]), row[7], int(row[9]), int(row[10])
        if not ctx.touches(path, start, end):
            continue
        worst = max(worst, ccn)
        was = before.get((path, name), 0)
        if ccn > limit and ccn > was:  # an old giant is not this change's fault
            first = next((n for n in range(start, end + 1) if ctx.touches(path, n)), start)
            ctx.add(Finding("lizard", "complexity", "static", "medium" if ccn > 2 * limit and was <= limit else "low",
                            f"`{name}` has cyclomatic complexity {ccn} over {nloc} lines (limit {limit}{f", {was} before" if was else ""}).", path, first,
                            fix="Split it into smaller functions, or replace nested branches with early returns or a table."))
    ctx.metrics["max_complexity"] = worst


def sarif(ctx: Ctx, doc: dict, tool: str, category: str) -> int:
    n = 0
    for r in (doc or {}).get("runs", []):
        name = tool or r.get("tool", {}).get("driver", {}).get("name", "sarif")
        for i in r.get("results", []):
            loc = (i.get("locations") or [{}])[0].get("physicalLocation", {})
            reg = loc.get("region", {})
            uri = loc.get("artifactLocation", {}).get("uri", "").removeprefix("file://")
            if tool == "biome" and re.match(r"lint/(complexity|style)/", i.get("ruleId", "")):  # about taste, often for a whole function
                if ctx.touches(uri, reg.get("startLine", 0)):
                    ctx.add(Finding(name, i["ruleId"], category, "info", i.get("message", {}).get("text", ""), uri, reg.get("startLine", 0)))
                continue
            ctx.add(Finding(name, i.get("ruleId", "issue"), category,
                            {"error": "high", "warning": "medium", "note": "info"}.get(i.get("level", "warning"), "low"),
                            i.get("message", {}).get("text", ""), uri, reg.get("startLine", 0), reg.get("endLine", 0)))
            n += 1
    return n


CHECKS = {
    "lint": [ruff, biome, shellcheck, hadolint, yamllint],
    "style": [clang_format, style.code_style],
    "static": [cppcheck, clang_tidy, heap_paths, guards, complexity],
    "security": [bandit, semgrep, secrets],
    "races": [data_races, call_context],
    "dma": [dma_safety],
}

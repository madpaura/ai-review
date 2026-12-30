"""Checks that only read the code. Nothing from the pull request is executed here."""
from __future__ import annotations

import csv
import re
import shlex
import xml.etree.ElementTree as ET
from pathlib import Path

from . import style
from .common import Ctx, Finding, format_findings, loads, run
from .dma import dma_safety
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


CPPCHECK_MEMORY = re.compile(r"leak|alloc|dealloc|uninit|nullPointer|bounds|bufferAccess|doubleFree|autoVariables|returnDangling|danglingLifetime|useAfter", re.I)


def cppcheck(ctx: Ctx):
    files = ctx.files(*C_EXT)
    if not files:
        return "no C or C++ changes"
    cfg = ctx.config.get("checks", {})
    cmd = ["cppcheck", "--enable=warning,performance,portability,style", "--inconclusive", "--inline-suppr",
           "--xml", "--quiet", "--suppress=missingInclude*", "--suppress=unusedStructMember", "--suppress=unmatchedSuppression",
           "--max-configs=8", *(f"-I{d}" for d in include_dirs(ctx))]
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
        misra = rule.startswith("misra")
        memory = bool(CPPCHECK_MEMORY.search(rule))
        sev = {"error": "high", "warning": "medium"}.get(e.get("severity"), "low")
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


def clang_tidy(ctx: Ctx):
    files = [f for f in ctx.files(*C_EXT) if not f.endswith((".h", ".hh", ".hpp"))]
    if not files:
        return "no C or C++ source changes"
    db = next((d for d in ("", "build") if (ctx.root / d / "compile_commands.json").is_file()), None)
    cmd = ["clang-tidy", "--quiet"]
    if not (ctx.root / ".clang-tidy").is_file():
        cmd.append("--checks=-*,clang-analyzer-*,bugprone-*,cert-*,performance-*,concurrency-*,-bugprone-easily-swappable-parameters,"
                   "-bugprone-reserved-identifier,-cert-dcl37-c,-cert-dcl51-cpp,-clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling")
    tail = ["-p", str(ctx.root / db)] if db is not None else []
    flags = [] if db is not None else ["--", *(f"-I{d}" for d in include_dirs(ctx)), *(ctx.config.get("build", {}).get("defines") or [])]
    r = run([*cmd, *tail, *files, *flags], ctx.root, 900)
    seen = set()
    for m in re.finditer(r"^(/?[^:\n]+):(\d+):\d+: (warning|error): (.+?) \[([^\]]+)\]$", r.out, re.M):
        rule = m[5].split(",")[0]
        if rule.startswith("clang-diagnostic") or (m[1], m[2], rule) in seen:
            continue
        seen.add((m[1], m[2], rule))
        memory = re.search(r"Malloc|NewDelete|NullDeref|StackAddress|uninitialized|cstring|leak", rule, re.I)
        sev = "high" if rule.startswith("clang-analyzer") and memory else "medium" if rule.startswith(("clang-analyzer", "bugprone")) else "low"
        ctx.add(Finding("clang-tidy", rule, "memory" if memory else "static", sev, m[4], m[1], int(m[2])))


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
    cfgs = ["--config", str(RULES)]
    own = ctx.root / ".semgrep"
    if own.is_dir():
        cfgs += ["--config", str(own)]
    r = run(["semgrep", "scan", "--json", "--quiet", "--metrics=off", "--disable-version-check", "--no-git-ignore",
             *cfgs, *files], ctx.root, 600)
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


def secrets(ctx: Ctx):
    files = [p for p in sorted(ctx.changed) if ctx.real(p) and not re.search(r"(package-lock\.json|\.lock|\.svg|\.min\.js)$", p)]
    if not files:
        return "no files"
    r = run(["detect-secrets", "scan", "--all-files", *files], ctx.root)
    for path, items in loads(r.out, {}).get("results", {}).items():
        for i in items:
            weak = i["type"] in ("Secret Keyword", "Hex High Entropy String", "Base64 High Entropy String")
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
    worst = 0
    for row in csv.reader(r.out.splitlines()):
        if len(row) < 11:
            continue
        nloc, ccn, path, name, start, end = int(row[0]), int(row[1]), ctx.rel(row[6]), row[7], int(row[9]), int(row[10])
        if not ctx.touches(path, start, end):
            continue
        worst = max(worst, ccn)
        if ccn > limit:
            first = next((n for n in range(start, end + 1) if ctx.touches(path, n)), start)
            ctx.add(Finding("lizard", "complexity", "static", "medium" if ccn > 2 * limit else "low",
                            f"`{name}` has cyclomatic complexity {ccn} over {nloc} lines (limit {limit}).", path, first,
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
            ctx.add(Finding(name, i.get("ruleId", "issue"), category,
                            {"error": "high", "warning": "medium", "note": "info"}.get(i.get("level", "warning"), "low"),
                            i.get("message", {}).get("text", ""), uri, reg.get("startLine", 0), reg.get("endLine", 0)))
            n += 1
    return n


CHECKS = {
    "lint": [ruff, biome, shellcheck, hadolint, yamllint],
    "style": [clang_format, style.code_style],
    "static": [cppcheck, clang_tidy, complexity],
    "security": [bandit, semgrep, secrets],
    "races": [data_races],
    "dma": [dma_safety],
}

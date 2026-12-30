"""Code style: what the team sets, what the repository's config files say, and what the existing code does, in that order.

`learn` reads the existing code once and returns a template. `code_style` and the formatters hold a change against the result.
"""
from __future__ import annotations

import io
import json
import os
import re
import tempfile
import tokenize
import tomllib
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from fnmatch import fnmatch
from functools import lru_cache
from pathlib import Path

import yaml

from . import fit, names
from .common import Ctx, Finding, run

LANGS = {"c": (".c", ".h"), "cpp": (".cc", ".cpp", ".cxx", ".hh", ".hpp"), "python": (".py",), "javascript": (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")}
BASE = Path("/base")
NATIVE = {"c": (".clang-format", "_clang-format"), "cpp": (".clang-format", "_clang-format"), "python": ("ruff.toml", ".ruff.toml"), "javascript": ("biome.json", "biome.jsonc")}
VENDOR = re.compile(r"(^|/)(vendor|vendors|third[-_]?party|3rd[-_]?party|external|extern|deps|node_modules|dist|CMSIS[^/]*|[^/]*HAL_Driver|FreeRTOS[^/]*|generated|\.[^/]+)/|\.min\.js$|_pb2\.py$|\.d\.ts$", re.I)
MADE = re.compile(r"@generated|\bgenerated (?:by|from|file)\b|do not edit", re.I)
GOOD_FIT = 0.95  # a formatter that would change more of the existing lines than this is not how the team writes
STEADY = 0.9


# ---- what the repository's own files say ---------------------------------------------------------

@dataclass
class Defined:
    native: str = ""  # a config file of the formatter that runs here
    files: list[str] = field(default_factory=list)
    values: dict = field(default_factory=dict)
    names: bool = False  # another tool already checks names
    formats: bool = True  # the native file is meant for formatting


def _load(p: Path) -> dict:
    """A small JSON, YAML or TOML file. Anything else counts as empty."""
    try:
        if p.is_symlink() or p.stat().st_size > 200_000:
            return {}
        text = p.read_text("utf-8", "replace")
        got = tomllib.loads(text) if p.suffix == ".toml" else yaml.safe_load(text)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError, yaml.YAMLError, RecursionError):
        return {}


def _editorconfig(root: Path, lang: str) -> dict:
    p, out, on = root / ".editorconfig", {}, False
    if not p.is_file() or p.is_symlink():
        return out
    for ln in p.read_text("utf-8", "replace").splitlines():
        ln = ln.strip()
        if ln.startswith("["):
            globs = re.sub(r"\{([^}]*)\}", lambda m: "(" + m[1].replace(",", "|") + ")", ln.strip("[]"))
            try:
                on = any(re.fullmatch(re.escape(globs).replace(r"\*", ".*").replace(r"\(", "(").replace(r"\)", ")").replace(r"\|", "|"), "x" + e) for e in LANGS[lang])
            except re.error:
                on = False
        elif on and "=" in ln and not ln.startswith(("#", ";")):
            k, _, v = ln.partition("=")
            out[k.strip().lower()] = v.strip().lower()
    style, size, width = out.get("indent_style"), out.get("indent_size"), out.get("max_line_length", "")
    got = {}
    if style == "tab":
        got["indent"] = "tab"
    elif style == "space" and size in ("2", "3", "4", "8"):
        got["indent"] = size
    if width.isdigit():
        got["line_length"] = int(width)
    return got


def defined(root: Path, lang: str) -> Defined:
    d = Defined(native=next((n for n in NATIVE[lang] if (root / n).is_file() and not (root / n).is_symlink()), ""))
    if edit := _editorconfig(root, lang):
        d.files.append(".editorconfig"); d.values |= edit
    if lang == "python":
        project = _load(root / "pyproject.toml").get("tool", {})
        black = project.get("black") if isinstance(project, dict) else None
        if isinstance(black, dict):
            d.files.append("pyproject.toml"); d.values |= {"line_length": int(black.get("line-length", 88)), "quotes": "" if black.get("skip-string-normalization") else "double"}
        ruff = _load(root / d.native) if d.native else project.get("ruff") if isinstance(project, dict) else None
        if isinstance(ruff, dict):
            d.native = d.native or "pyproject.toml"
            d.formats = "format" in ruff
            d.names = bool(re.search(r"""['"]N(8\d*)?['"]""", json.dumps(ruff)))
            if isinstance(ruff.get("line-length"), int):
                d.values["line_length"] = ruff["line-length"]
    elif lang == "javascript" and not d.native:
        for n in (".prettierrc", ".prettierrc.json", ".prettierrc.yaml", ".prettierrc.yml", ".prettierrc.toml"):
            if p := _load(root / n):
                d.files.append(n)
                d.values |= {"indent": "tab" if p.get("useTabs") else str(p.get("tabWidth", 2)), "line_length": int(p.get("printWidth", 80)), "quotes": "single" if p.get("singleQuote") else "double"}
                break
    elif lang in ("c", "cpp"):
        tidy = root / ".clang-tidy"
        d.names = tidy.is_file() and not tidy.is_symlink() and "identifier-naming" in tidy.read_text("utf-8", "replace")
        if d.names:
            d.files.append(".clang-tidy")
    if d.native and d.native not in d.files:
        d.files.insert(0, d.native)
    return d


# ---- which style counts ----------------------------------------------------------------------------

@dataclass
class Rule:
    value: str | int
    source: str  # team | repository | learned
    share: float = 0


@dataclass
class Style:
    values: dict[str, Rule]
    config: str = ""  # text for the formatter, or empty
    native: bool = False  # the formatter reads its file in the repository
    plain: bool = False  # the formatter's own defaults
    source: str = ""
    team: dict = field(default_factory=dict)  # indentation, line length and quotes set by the team, on top of the config

    @property
    def formats(self) -> bool:
        return bool(self.config or self.native or self.plain)

    @property
    def weight(self) -> str:
        """What the team decided is worth a comment. What was only observed goes to the list in the summary."""
        return "low" if self.source == "team" or self.team else "info"


def resolve(ctx: Ctx, lang: str) -> Style:
    checks, conf = ctx.config.get("checks", {}).get("style", "auto"), ctx.config.get("style") or {}
    if checks == "off":
        return Style({})
    mine, repo = conf.get(lang) or {}, defined(ctx.root, lang)
    learned = ((ctx.config.get("learned") or {}).get("languages") or {}).get(lang) or {} if conf.get("from_code", True) else {}
    off = set(mine.get("off") or [])
    values: dict[str, Rule] = {}
    for k in ("indent", "line_length", "quotes", *names.KINDS):
        if k in off:
            continue
        if mine.get(k):
            values[k] = Rule(mine[k], "team")
        elif repo.values.get(k):
            values[k] = Rule(repo.values[k], "repository")
        elif (v := (learned.get("values") or {}).get(k)) and not (k in names.KINDS and repo.names):
            values[k] = Rule(v["value"], "learned", v["share"])
    out = Style(values, team={k: values[k].value for k in ("indent", "line_length", "quotes") if k in values and values[k].source == "team"})
    form = learned.get("formatter") or {}
    if "format" in off:
        pass
    elif mine.get("config"):
        out.config, out.source = mine["config"], "team"
    elif repo.native and (repo.formats or form.get("use") or checks == "always"):
        out.native, out.source = True, "repository"
    elif form.get("use") and not repo.native:
        out.config, out.source = form["config"], "learned"
    elif checks == "always":
        out.plain, out.source = True, "formatter"
    return out


def cpp_headers(ctx: Ctx) -> bool:
    known = (ctx.config.get("learned") or {}).get("cpp_headers")
    return known if known is not None else _mostly_cpp(str(ctx.root))


@lru_cache(maxsize=4)
def _mostly_cpp(root: str) -> bool:
    """Whether .h files belong to C++: most of the sources beside them do."""
    c = cpp = 0
    for _, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d != ".git"]
        c += sum(f.endswith(".c") for f in files)
        cpp += sum(f.endswith(LANGS["cpp"][:3]) for f in files)
    return cpp > c


def lang_of(path: str, headers_are_cpp: bool) -> str | None:
    p = path.lower()
    if p.endswith(".h") and headers_are_cpp:
        return "cpp"
    return next((k for k, exts in LANGS.items() if p.endswith(exts)), None)


def by_lang(ctx: Ctx, *langs: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    over = any(p.lower().endswith(".h") for p in ctx.changed) and cpp_headers(ctx)
    for p in ctx.files(*(e for k in LANGS for e in LANGS[k])):
        if (k := lang_of(p, over)) and (not langs or k in langs):
            out.setdefault(k, []).append(p)
    return out


# ---- options for the formatters ----------------------------------------------------------------------

def _keep(name: str, text: str) -> str:
    d = tempfile.mkdtemp(prefix="style-")
    Path(d, name).write_text(text)
    return d


def clang_args(ctx: Ctx, style: Style, sample: str) -> list[str]:
    if style.native and not style.team:
        return ["--style=file", "--fallback-style=LLVM"]
    text = style.config
    if style.team:
        base = ["--style=file:" + str(Path(_keep(".clang-format", text), ".clang-format"))] if text else ["--style=file" if style.native else "--style=LLVM"]
        text = run(["clang-format", *base, "--dump-config", "./" + sample], ctx.root).out
        change = {}
        if n := style.team.get("line_length"):
            change["ColumnLimit"] = n
        if i := style.team.get("indent"):
            change |= {"UseTab": "ForContinuationAndIndentation", "IndentWidth": 8, "TabWidth": 8} if i == "tab" else {"UseTab": "Never", "IndentWidth": int(i)}
        for k, v in change.items():
            text = re.sub(rf"^{k}:.*$", f"{k}: {v}", text, flags=re.M)
    return ["--style=file:" + str(Path(_keep(".clang-format", text), ".clang-format")) if text else "--style=LLVM"]


def ruff_args(style: Style) -> list[str]:
    """For `ruff check` as well, where only a config of the team's own counts."""
    out = ["--config", str(Path(_keep("ruff.toml", style.config), "ruff.toml"))] if style.config else []
    if n := style.team.get("line_length"):
        out += ["--config", f"line-length={n}"]
    if i := style.team.get("indent"):
        out += ["--config", "format.indent-style='tab'"] if i == "tab" else ["--config", f"indent-width={i}"]
    if q := style.team.get("quotes"):
        out += ["--config", f"format.quote-style='{q}'"]
    return out


def biome_args(style: Style) -> list[str]:
    out = [f"--config-path={_keep('biome.json', style.config)}"] if style.config else []
    if n := style.team.get("line_length"):
        out.append(f"--line-width={n}")
    if i := style.team.get("indent"):
        out += ["--indent-style=tab"] if i == "tab" else ["--indent-style=space", f"--indent-width={i}"]
    if q := style.team.get("quotes"):
        out.append(f"--javascript-formatter-quote-style={q}")
    return out


# ---- the check -----------------------------------------------------------------------------------------

CASE_WORDS = {k: names.KINDS[k].lower() + ("es" if k.endswith("sses") else "s") for k in names.KINDS} | {"tags": "struct, union and enum tags", "constants": "macros and enum values"}


def why(kind: str, rule: Rule) -> str:
    said = "the pattern `" + rule.value.strip("/") + "`" if str(rule.value).startswith("/") else f"`{rule.value}`"
    if rule.source == "learned":
        return f"{int(rule.share * 100)}% of the {CASE_WORDS[kind]} here follow {said}"
    return f"the team's style for {CASE_WORDS[kind]} is {said}"


def level(rule: Rule) -> str:
    return "low" if rule.source == "team" else "info"


def known(ctx: Ctx, wanted: set[str]) -> set[str]:
    """Names that the code used before this change, such as a callback that a library calls. They are not this author's choice."""
    if not wanted or not BASE.is_dir():
        return set()
    list_ = Path(_keep("names", "\n".join(sorted(wanted)) + "\n"), "names")
    r = run(["grep", "-rIowhF", "--exclude-dir=.git", "-f", str(list_), "."], BASE, 120)
    return set(r.out.split())


def code_style(ctx: Ctx):
    files = by_lang(ctx)
    conf = ctx.config.get("style") or {}
    own = conf.get("rules") or []
    if ctx.config.get("checks", {}).get("style", "auto") == "off":
        return "turned off"
    wrong: list[tuple[str, str, str, int, Rule]] = []
    told = {}
    for lang, paths in files.items():
        st = resolve(ctx, lang)
        told[lang] = {k: r.value for k, r in st.values.items()} | ({"formatter": st.source} if st.formats else {})
        wanted = {k: r for k, r in st.values.items() if k in names.KINDS}
        for p in paths:
            text = (ctx.root / p).read_text("utf-8", "replace")
            if wanted:
                for kind, name, line in dict.fromkeys(names.declared(lang, p, text)):
                    if (r := wanted.get(kind)) and ctx.touches(p, line) and len(name.strip("_")) > 2 and not names.follows(name, r.value) and not re.search(r"(_IRQ|_|Exception_)Handler$|Callback$", name):
                        wrong.append((kind, name, p, line, r))
            _lines(ctx, lang, p, text, st)
    old = known(ctx, {n for _, n, *_ in wrong})
    said = set()
    for kind, name, p, line, r in wrong:
        if name in old or (p, kind, name) in said:
            continue
        said.add((p, kind, name))
        better = names.renamed(name, r.value)
        ctx.add(Finding("code-style", f"naming-{kind}", "style", level(r), f"{names.KINDS[kind]} `{name}` " + (f"should be `{better}`" if better else "does not follow the naming style") + f": {why(kind, r)}.", p, line))
    _own_rules(ctx, own)
    ctx.metrics["style"] = told
    if not files and not own:
        return "no changes in C, C++, Python, JavaScript or TypeScript"


def _lines(ctx: Ctx, lang: str, p: str, text: str, st: Style) -> None:
    """Indentation, length and quotes, where no formatter looks after them. One finding per file each."""
    lines = text.splitlines()
    changed = [n for n in range(1, len(lines) + 1) if ctx.touches(p, n)]
    free = st.formats and lang in ("c", "cpp") and _no_limit(ctx, st, p)  # such a formatter leaves long lines alone

    def tell(rule: str, r: Rule, hit: list[int], one: str, many: str) -> None:
        if hit:
            ctx.add(Finding("code-style", rule, "style", level(r), one if len(hit) == 1 else f"{len(hit)} lines here {many}", p, hit[0]))

    if (r := st.values.get("line_length")) and (free or not st.formats):
        tab = 8 if lang in ("c", "cpp") else 4
        hit = [n for n in changed if len(lines[n - 1].expandtabs(tab)) > int(r.value) and "://" not in lines[n - 1]]
        tell("line-length", r, hit, f"This line is longer than the {r.value} characters used here.", f"are longer than the {r.value} characters used here.")
    if st.formats:
        return
    if r := st.values.get("indent"):
        tabs = r.value == "tab"
        hit = [n for n in changed if (re.match(r" {4,}(?!\*)\S", lines[n - 1]) if tabs else re.match(r" *\t\s*\S", lines[n - 1]))]
        word = "tabs" if tabs else "spaces"
        tell("indent", r, hit, f"This line is not indented with {word}, as the code here is.", f"are not indented with {word}, as the code here is.")
    if r := st.values.get("quotes"):
        hit = sorted({n for n, q in quotes(lang, p, text) if q != r.value and ctx.touches(p, n)})
        tell("quotes", r, hit, f"Strings here use {r.value} quotes.", f"have strings without the {r.value} quotes used here.")


def _no_limit(ctx: Ctx, st: Style, p: str) -> bool:
    if st.team.get("line_length"):
        return False
    text = st.config or (run(["clang-format", "--style=file", "--dump-config", "./" + p], ctx.root).out if st.native else "")
    return re.search(r"^ColumnLimit:\s*0\s*$", text, re.M) is not None


def quotes(lang: str, path: str, text: str) -> list[tuple[int, str]]:
    """Line and kind of each plain string whose quotes are a free choice."""
    out = []
    if lang == "python":
        try:
            for t in tokenize.generate_tokens(io.StringIO(text).readline):
                if t.type == tokenize.STRING and (m := re.fullmatch(r"(?s)[a-zA-Z]*(['\"])(?!\1\1)(.*)\1", t.string)) and not re.search(r"['\"]", m[2]):
                    out.append((t.start[0], "single" if m[1] == "'" else "double"))
        except (tokenize.TokenError, SyntaxError, ValueError):
            pass
    elif lang == "javascript":
        stack = [names.parser(names.grammar(path)).parse(text.encode()).root_node]
        while stack:
            n = stack.pop()
            if n.type == "string" and n.parent.type != "jsx_attribute":
                s = n.text.decode("utf-8", "replace")
                if not re.search(r"['\"]", s[1:-1]):
                    out.append((n.start_point[0] + 1, "single" if s[0] == "'" else "double"))
            stack += n.children
    return out


def _own_rules(ctx: Ctx, rules: list[dict]) -> None:
    for rule in rules:
        pattern, paths = re.compile(rule["pattern"]), rule.get("paths") or ""
        ident = re.sub(r"[^a-z0-9]+", "-", rule["name"].lower()).strip("-")[:80] or "rule"
        for p in sorted(ctx.changed):
            if not ctx.real(p) or paths and not matches(p, paths):
                continue
            for n, ln in enumerate((ctx.root / p).read_text("utf-8", "replace").splitlines(), 1):
                if ctx.touches(p, n) and len(ln) < 2000 and pattern.search(ln):
                    ctx.add(Finding("code-style", ident, "style", "low", rule.get("message") or f"This breaks the team's rule \"{rule['name']}\".", p, n))


def matches(path: str, glob: str) -> bool:
    return fnmatch(path, glob) or (glob.startswith("**/") and fnmatch(path, glob[3:]))


# ---- learning -----------------------------------------------------------------------------------------------

def learn(ctx: Ctx) -> dict:
    """A template of the style that the existing code follows."""
    found: dict[str, list[str]] = {}
    ignore = ctx.config.get("ignore") or []
    over = _mostly_cpp(str(ctx.root))
    for d, dirs, files in os.walk(ctx.root):
        rel = os.path.relpath(d, ctx.root)
        dirs[:] = sorted(x for x in dirs if not VENDOR.search(os.path.normpath(f"{rel}/{x}") + "/") and not (Path(d) / x).is_symlink())
        for f in sorted(files):
            p = os.path.normpath(f"{rel}/{f}")
            if (k := lang_of(p, over)) and ctx.real(p) and not VENDOR.search(p) and not any(matches(p, g) for g in ignore):
                found.setdefault(k, []).append(p)
    recent = [p for p in ctx.config.get("recent") or [] if isinstance(p, str)]
    out: dict = {"cpp_headers": over, "languages": {}, "lint": {}}
    picked: list[str] = []
    for lang, paths in found.items():
        texts = _pick(ctx.root, paths, recent)
        if len(texts) < 3 and sum(t.count("\n") for t in texts.values()) < 300:
            continue
        picked += texts
        out["languages"][lang] = _measure(ctx, lang, texts, len(paths))
    out["lint"] = _tolerated(ctx, picked)
    return out


def _pick(root: Path, paths: list[str], recent: list[str], most: int = 300) -> dict[str, str]:
    """Files that the team works on, or, where the history says too little, some from all over."""
    have = set(paths)
    worked = [p for p in recent if p in have]
    order = worked if len(worked) >= 10 else [*worked, *_spread([p for p in paths if p not in set(worked)], most)]
    out: dict[str, str] = {}
    for p in order:
        if len(out) >= most:
            break
        try:
            text = (root / p).read_text("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        n = text.count("\n") + 1
        if 5 <= n <= 6000 and len(text) / n < 200 and not MADE.search("\n".join(text.split("\n", 15)[:15])):
            out[p] = text.replace("\r\n", "\n")
    return out


def _spread(items: list, n: int) -> list:
    return items if len(items) <= n else [items[i * len(items) // n] for i in range(n)]


LENGTHS = (80, 88, 100, 110, 120, 132, 140, 160)


def _measure(ctx: Ctx, lang: str, texts: dict[str, str], total: int) -> dict:
    values: dict[str, dict] = {}
    mixed: dict[str, dict] = {}
    seen: dict[str, dict[str, None]] = {k: {} for k in names.KINDS}
    for p, t in texts.items():
        for kind, name, _ in names.declared(lang, p, t):
            seen[kind][name] = None
    for kind, ns in seen.items():
        if got := names.usual(list(ns)):
            (values if got["share"] >= STEADY else mixed)[kind] = got

    lines = [ln for t in texts.values() for ln in t.split("\n") if ln.strip()]
    indented = [ln for ln in lines if re.match(r"[ \t]+(?![*\s])", ln)]
    if len(indented) >= 50:
        tabs = sum(ln[0] == "\t" for ln in indented) / len(indented)
        steps: Counter = Counter()
        for t in texts.values():
            last = 0
            for ln in t.split("\n"):
                if not ln.strip() or re.match(r"\s*\*", ln):
                    continue
                n = len(ln) - len(ln.lstrip(" "))
                if n > last and not ln.startswith("\t"):
                    steps[n - last] += 1
                last = n
        width, n = max(((w, steps[w]) for w in (2, 3, 4, 8)), key=lambda x: x[1])
        got = {"value": "tab" if tabs >= 0.5 else str(width), "share": round(max(tabs, 1 - tabs), 3), "seen": len(indented), "against": []}
        if tabs >= 0.5 or n >= 0.5 * sum(steps.values()):
            (values if got["share"] >= STEADY else mixed)["indent"] = got
    if len(lines) >= 300:
        tab = 8 if lang in ("c", "cpp") else 4
        size = [len(ln.expandtabs(tab)) for ln in lines]
        for limit in LENGTHS:
            if (share := sum(n <= limit for n in size) / len(size)) >= 0.99:
                values["line_length"] = {"value": limit, "share": round(share, 3), "seen": len(size), "against": []}
                break
    if lang in ("python", "javascript"):
        q = Counter(k for p, t in texts.items() for _, k in quotes(lang, p, t))
        if (n := sum(q.values())) >= 20:
            best, count = q.most_common(1)[0]
            got = {"value": best, "share": round(count / n, 3), "seen": n, "against": []}
            (values if got["share"] >= STEADY else mixed)["quotes"] = got

    repo = defined(ctx.root, lang)
    form = None if repo.native and repo.formats else fit.find(lang, texts, values, ctx.root / repo.native if repo.native else None)
    if form:
        form["use"] = form["fit"] >= GOOD_FIT and len(lines) >= 200  # a few lines fit almost anything
    return {"files": total, "read": len(texts), "lines": len(lines), "defined": repo.files, "repository": {k: v for k, v in repo.values.items() if v}, "names_elsewhere": repo.names, "native": bool(repo.native and repo.formats), "values": values, "mixed": mixed, "formatter": form}


def _tolerated(ctx: Ctx, paths: list[str]) -> dict:
    """Lint rules of little weight that much of the existing code breaks. Asking for them in a change would only be noise."""
    from .static import CHECKS
    every = [str(p.relative_to(ctx.root)) for ext in ("*.sh", "*.yml", "*.yaml") for p in ctx.root.rglob(ext)]
    more = _spread(sorted(p for p in every if not VENDOR.search(p)), 100)
    probe = Ctx(ctx.root, ctx.config | {"checks": {"style": "off"}}, {p: [[1, 10**9]] for p in [*_spread(paths, 200), *more]})
    for tool in CHECKS["lint"]:
        try:
            tool(probe)
        except Exception as e:  # a tool that fails here only means that nothing is learned from it
            ctx.tools.append({"name": tool.__name__, "status": "failed", "detail": str(e)[:300]})
    kind = lambda p: "yaml" if p.endswith((".yml", ".yaml")) else os.path.splitext(p)[1]  # noqa: E731
    sizes = Counter(kind(p) for p in probe.changed)
    hit: dict[tuple[str, str], set[str]] = {}
    say: dict[tuple[str, str], str] = {}
    for f in probe.findings:
        real = f.tool == "ruff" and re.match(r"F\d|E9|W605", f.rule)  # unused imports and the like are mistakes, however common
        if f.category == "lint" and not real and (f.severity in ("info", "low") or f.tool == "biome" and re.search(r"lint/(style|complexity)/", f.rule)):
            hit.setdefault((f.tool, f.rule), set()).add(f.path)
            say.setdefault((f.tool, f.rule), f.message[:200])
    out = {}
    for (tool, rule), where in hit.items():
        of = sum(n for k, n in sizes.items() if k in {kind(p) for p in where})
        if len(where) >= 5 and len(where) >= 0.3 * of and not _configured(ctx.root, tool):
            out[f"{tool}/{rule}"] = {"files": len(where), "of": of, "message": say[(tool, rule)]}
    return dict(sorted(out.items()))


def _configured(root: Path, tool: str) -> bool:
    """Whether the repository says itself which rules of this tool it wants."""
    if tool == "ruff":
        return bool(defined(root, "python").native)
    return any((root / n).is_file() for n in {"biome": ("biome.json", "biome.jsonc"), "shellcheck": (".shellcheckrc",), "hadolint": (".hadolint.yaml",), "yamllint": (".yamllint", ".yamllint.yaml", ".yamllint.yml")}.get(tool, ()))


def changed_share(before: str, after: str) -> tuple[int, int]:
    """How many lines a formatter would touch, of how many."""
    a, b = before.splitlines(), after.splitlines()
    n = sum(max(i2 - i1, 1) for tag, i1, i2, _, _ in SequenceMatcher(None, a, b, autojunk=len(a) > 2000).get_opcodes() if tag != "equal")
    return n, len(a)

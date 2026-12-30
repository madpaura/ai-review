"""Finds the formatter options that change the existing code the least.

Part of the files is used for the search and the rest to measure how well the result fits code it has not seen.
"""
from __future__ import annotations

import itertools
import json
import re
import shutil
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

from .common import run

SEARCH_LINES, PROOF_LINES = 5000, 5000
BASES = ("LLVM", "Google", "Mozilla", "WebKit", "Microsoft", "GNU")
# For each option the values to try. The first that is best stays, so the harmless one comes first.
OPTIONS: list[tuple[str, tuple]] = [
    ("SortIncludes", ("Never", "CaseSensitive")), ("ReflowComments", (False, True)), ("ColumnLimit", (0, 80, 100, 120)),
    ("BreakBeforeBraces", ("Attach", "Linux", "Allman", "Stroustrup", "Mozilla", "WebKit", "GNU")), ("PointerAlignment", ("Right", "Left", "Middle")),
    ("SpaceBeforeParens", ("ControlStatements", "Never", "Always", "ControlStatementsExceptControlMacros")), ("SpaceAfterCStyleCast", (False, True)),
    ("IndentCaseLabels", (False, True)), ("IndentCaseBlocks", (False, True)), ("ContinuationIndentWidth", (4, 2, 8)), ("AlignAfterOpenBracket", ("Align", "DontAlign", "AlwaysBreak")), ("AlignOperands", ("Align", "DontAlign")),
    ("AlignTrailingComments", ({"Kind": "Leave"}, {"Kind": "Always"}, {"Kind": "Never"})), ("SpacesBeforeTrailingComments", (1, 2)),
    ("AlignConsecutiveMacros", ("None", "Consecutive", "AcrossEmptyLines", "AcrossComments", "AcrossEmptyLinesAndComments")),
    ("AlignConsecutiveAssignments", ("None", "Consecutive", "AcrossEmptyLines")), ("AlignConsecutiveDeclarations", ("None", "Consecutive", "AcrossEmptyLines")),
    ("AlignEscapedNewlines", ("Left", "Right", "DontAlign")), ("AllowShortFunctionsOnASingleLine", ("None", "Empty", "Inline", "All")),
    ("AllowShortIfStatementsOnASingleLine", ("Never", "WithoutElse", "AllIfsAndElse")), ("AllowShortLoopsOnASingleLine", (False, True)), ("AllowShortBlocksOnASingleLine", ("Never", "Empty", "Always")),
    ("AllowShortCaseLabelsOnASingleLine", (False, True)), ("AllowShortEnumsOnASingleLine", (True, False)), ("Cpp11BracedListStyle", (True, False)), ("SpaceBeforeCpp11BracedList", (False, True)), ("BreakBeforeBinaryOperators", ("None", "NonAssignment", "All")),
    ("IndentPPDirectives", ("None", "AfterHash", "BeforeHash")), ("AlwaysBreakAfterReturnType", ("None", "TopLevelDefinitions", "All")), ("MaxEmptyLinesToKeep", (1, 2, 3)), ("KeepEmptyLinesAtTheStartOfBlocks", (True, False)),
    ("BinPackParameters", (True, False)), ("BinPackArguments", (True, False)), ("SpacesInParens", ("Never", {"Other": True})), ("SpaceBeforeSquareBrackets", (False, True)), ("SeparateDefinitionBlocks", ("Leave", "Always")),
]
ONLY_CPP = [("AccessModifierOffset", (-2, -4, 0, -1, -3)), ("NamespaceIndentation", ("None", "All", "Inner")), ("FixNamespaceComments", (False, True)), ("SpaceAfterTemplateKeyword", (True, False)), ("BreakConstructorInitializers", ("BeforeColon", "BeforeComma", "AfterColon")), ("PackConstructorInitializers", ("BinPack", "Never", "CurrentLine")), ("SortUsingDeclarations", ("Never", "Lexicographic"))]


class Files:
    """Some files in a folder of their own, and what they hold."""

    def __init__(self, texts: dict[str, str]):
        self.dir, self.texts = Path(tempfile.mkdtemp(prefix="fit-")), {}
        for i, (p, t) in enumerate(texts.items()):
            self.texts[f"{i}{Path(p).suffix}"] = t
        for n, t in self.texts.items():
            (self.dir / n).write_text(t)
        self.total = sum(t.count("\n") + 1 for t in texts.values())
        self.bag = _bag("\n".join(self.texts.values()))

    def cost(self, formatted: str | None) -> int:
        """Lines that are gone or new, whichever is more. Rough but fast."""
        if formatted is None:
            return self.total
        new = _bag(formatted)
        return max((self.bag - new).total(), (new - self.bag).total())


def _bag(text: str) -> Counter:
    """Each line, and with an include the one before it, so that sorting them counts."""
    out, last = Counter(), ""
    for ln in text.split("\n"):
        out[ln if not ln.startswith("#include") else last + ln] += 1
        last = ln
    return out


def halves(texts: dict[str, str]) -> tuple[Files, Files]:
    parts: list[dict[str, str]] = [{}, {}]
    room = [SEARCH_LINES, PROOF_LINES]
    # Every other file goes to the other part. Whatever is too large for its part is left out.
    for i, (p, t) in enumerate(texts.items()):
        n = t.count("\n") + 1
        side = i % 2
        if n <= room[side]:
            parts[side][p] = t
            room[side] -= n
    if not parts[0] or not parts[1]:
        parts = [dict(texts), dict(texts)]
    return Files(parts[0]), Files(parts[1])


def proof(files: Files, formatted: dict[str, str]) -> float:
    from .style import changed_share
    n = total = 0
    for name, text in files.texts.items():
        a, b = changed_share(text, formatted.get(name, ""))
        n, total = n + a, total + b
    return round(1 - n / max(total, 1), 3)


def find(lang: str, texts: dict[str, str], values: dict, native: Path | None) -> dict | None:
    """The best options as a config file, and the share of lines it leaves as they are."""
    if not shutil.which({"python": "ruff", "javascript": "biome"}.get(lang, "clang-format")):
        return None
    search, check = halves(texts)
    try:
        return {"c": _clang, "cpp": _clang, "python": _ruff, "javascript": _biome}[lang](lang, search, check, values, native)
    finally:
        shutil.rmtree(search.dir, ignore_errors=True)
        shutil.rmtree(check.dir, ignore_errors=True)


def _clang(lang: str, search: Files, check: Files, values: dict, native: Path | None) -> dict:
    def out(files: Files, opts: dict, only: list[str] | None = None) -> str | None:
        r = run(["clang-format", "--style=" + json.dumps(opts), *("./" + n for n in only or files.texts)], files.dir, 60)
        return r.out if r.code == 0 else None

    indent = values.get("indent", {}).get("value")
    start = {"UseTab": "ForContinuationAndIndentation", "TabWidth": 8, "IndentWidth": 8} if indent == "tab" else {"UseTab": "Never", "IndentWidth": int(indent or 4)}
    start |= {k: v[0] for k, v in OPTIONS[:3]} | {"DerivePointerAlignment": False}
    tries = list(OPTIONS) + (ONLY_CPP if lang == "cpp" else [])
    if indent == "tab":
        tries.insert(0, ("UseTab", ("ForContinuationAndIndentation", "Always", "ForIndentation", "AlignWithSpaces")))
        tries.insert(1, ("TabWidth", (8, 4)))
        tries.insert(2, ("IndentWidth", (8, 4)))
    with ThreadPoolExecutor(4) as pool:
        cost = lambda opts: search.cost(out(search, opts))  # noqa: E731
        firsts = [{"BasedOnStyle": b, **start} for b in BASES]
        costs = list(pool.map(cost, firsts))
        at = min(range(len(firsts)), key=lambda i: costs[i])
        best, low = firsts[at], costs[at]
        dump = run(["clang-format", f"--style={best['BasedOnStyle']}", "--dump-config"], search.dir).out
        built_in = yaml.safe_load(dump) or {}
        for _ in range(2):
            before = low
            for name, choices in tries:
                now = best.get(name, built_in.get(name))
                options = [{**best, name: v} for v in choices if v != now]
                for opts, c in zip(options, pool.map(cost, options), strict=True):
                    if c < low - search.total // 5000 or c == low and opts[name] == choices[0] and name in best:
                        best, low = opts, c
            if low == before:
                break
    shown = {k: v for k, v in best.items() if k in ("BasedOnStyle", "IndentWidth", "UseTab", "ColumnLimit", "SortIncludes") or built_in.get(k) != v}
    done = {n: out(check, best, [n]) or "" for n in check.texts}
    return {"name": "clang-format", "config": yaml.safe_dump(shown, sort_keys=False), "fit": proof(check, done)}


def _ruff(lang: str, search: Files, check: Files, values: dict, native: Path | None) -> dict:
    indent, width = values.get("indent", {}).get("value", "4"), values.get("line_length", {}).get("value", 88)
    if native:  # only whether the formatter fits is open; the options are in the repository
        config = native.read_text("utf-8", "replace") if native.name != "pyproject.toml" else ""
        fixed = ["--config", str(native)]
        return {"name": "ruff", "config": config, "fit": _ruff_fit(check, fixed)}

    def args(w: int, q: str) -> list[str]:
        out = ["--isolated", "--config", f"line-length={w}", "--config", f"format.quote-style='{q}'"]
        return out + (["--config", "format.indent-style='tab'"] if indent == "tab" else ["--config", f"indent-width={indent}"])

    tries = list(itertools.product(dict.fromkeys((width, 79, 88, 100, 120)), ("double", "single", "preserve")))
    with ThreadPoolExecutor(4) as pool:
        scores = list(pool.map(lambda x: _ruff_fit(search, args(*x)), tries))
    w, q = tries[max(range(len(tries)), key=lambda i: scores[i])]
    text = f"line-length = {w}\n" + ("" if indent == "tab" else f"indent-width = {indent}\n") + f'\n[format]\nquote-style = "{q}"\n' + ('indent-style = "tab"\n' if indent == "tab" else "")
    return {"name": "ruff", "config": text, "fit": _ruff_fit(check, args(w, q))}


def _ruff_fit(files: Files, args: list[str]) -> float:
    r = run(["ruff", "format", "--diff", "--no-cache", *args, "."], files.dir, 60)
    if r.code not in (0, 1):
        return 0
    minus = len(re.findall(r"^-(?!-- )", r.out, re.M))
    return round(1 - max(minus, len(re.findall(r"^@@", r.out, re.M))) / max(files.total, 1), 3)


def _biome(lang: str, search: Files, check: Files, values: dict, native: Path | None) -> dict:
    def config(width: int, quote: str, semi: str, comma: str, arrow: str) -> str:
        indent = values.get("indent", {}).get("value", "2")
        shape = {"indentStyle": "tab"} if indent == "tab" else {"indentStyle": "space", "indentWidth": int(indent)}
        return json.dumps({"formatter": {**shape, "lineWidth": width}, "javascript": {"formatter": {"quoteStyle": quote, "semicolons": semi, "trailingCommas": comma, "arrowParentheses": arrow}}}, indent=2)

    def out(files: Files, text: str) -> dict[str, str]:
        with tempfile.TemporaryDirectory(prefix="biome-") as d:
            conf, code = Path(d, "conf"), Path(d, "code")
            conf.mkdir()
            (conf / "biome.json").write_text(text)
            shutil.copytree(files.dir, code)
            run(["biome", "format", "--write", f"--config-path={conf}", "--max-diagnostics=1", "."], code, 60)
            return {n: (code / n).read_text() for n in files.texts}

    best = [values.get("line_length", {}).get("value", 80), values.get("quotes", {}).get("value", "double"), "always", "all", "always"]
    choices = [tuple(dict.fromkeys((best[0], 80, 100, 120))), ("double", "single"), ("always", "asNeeded"), ("all", "es5", "none"), ("always", "asNeeded")]
    cost = lambda c: search.cost("\n".join(out(search, config(*c)).values()))  # noqa: E731
    low = cost(best)
    for i, values_ in enumerate(choices):
        for v in values_:
            c = [*best[:i], v, *best[i + 1:]]
            if v != best[i] and (n := cost(c)) < low:
                best, low = c, n
    text = config(*best)
    return {"name": "biome", "config": text, "fit": proof(check, out(check, text))}

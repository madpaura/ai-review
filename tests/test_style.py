"""Code style: learned from the existing code, taken from the repository, or set by the team."""
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "analyzer"))
pytest.importorskip("yaml")
from review_analyzer import names, style  # noqa: E402
from review_analyzer.common import Ctx  # noqa: E402
from review_analyzer.static import clang_format, ruff  # noqa: E402

needs = lambda tool: pytest.mark.skipif(not shutil.which(tool), reason=f"needs {tool}")  # noqa: E731


def write(root, files):
    for n, t in files.items():
        (root / n).parent.mkdir(parents=True, exist_ok=True)
        (root / n).write_text(t)


def old_c(i):
    return f"""#include "dev.h"

#define DEV{i}_MAX_LEN 64
#define DEV{i}_RETRY_COUNT 3

typedef struct
{{
    int frame_len;
}} dev{i}_state_t;

static int g_last_error{i};
static int g_retry_total{i};

int dev{i}_read_frame(char *out_buf{i}, int buf_len{i})
{{
    int byte_count = 0;

    if (buf_len{i} > DEV{i}_MAX_LEN)
    {{
        return -1;
    }}
    while (byte_count < buf_len{i})
    {{
        out_buf{i}[byte_count++] = 0;
    }}
    return byte_count;
}}

void dev{i}_reset_all(void)
{{
    g_last_error{i} = 0;
    g_retry_total{i} = 0;
}}
"""


NEW_C = """#include "dev.h"

static int lastFault;

int ReadFrame(char* outBuf, int buf_len) {
  int byteCount = 0;
  if (buf_len > 4) { return -1; }
  return byteCount;
}

void SysTick_Handler(void)
{
    lastFault = 0;
}
"""


@pytest.fixture
def world(tmp_path, monkeypatch):
    """The code before the change in /base, and the change in /src."""
    base, head = tmp_path / "base", tmp_path / "head"
    base.mkdir()
    head.mkdir()
    monkeypatch.setattr(style, "BASE", base)
    monkeypatch.setattr(names, "_parsers", {})
    style._mostly_cpp.cache_clear()

    def go(old, new, own=None, mode="auto", tools=(style.code_style,), changed=None):
        write(base, old)
        write(head, {**old, **new})
        learned = style.learn(Ctx(base, {}, {}))
        ctx = Ctx(head, {"style": own or {}, "checks": {"style": mode}, "learned": learned}, changed or {n: [[1, 9999]] for n in new})
        ctx.notes = [t(ctx) or "" for t in tools]
        ctx.by_rule = {}
        for f in ctx.findings:
            ctx.by_rule.setdefault(f.rule, []).append(f)
        return learned, ctx
    return go


OLD = {f"src/dev{i}.c": old_c(i) for i in range(12)}


@needs("clang-format")
def test_learns_from_c_and_holds_a_change_against_it(world):
    learned, ctx = world(OLD, {"src/new.c": NEW_C}, tools=(style.code_style, clang_format))
    c = learned["languages"]["c"]
    got = {k: v["value"] for k, v in c["values"].items()}
    assert got["functions"] == "snake_case" and got["types"] == "{snake_case}_t" and got["globals"] == "g_{snake_case}" and got["constants"] == "UPPER_CASE" and got["indent"] == "4"
    assert c["formatter"]["use"] and c["formatter"]["fit"] == 1 and "Microsoft" in c["formatter"]["config"]  # its name for braces on their own line
    said = [f.message for f in ctx.by_rule["naming-functions"]]
    assert said == ["Function `ReadFrame` should be `read_frame`: 100% of the functions here follow `snake_case`."]  # not the interrupt handler
    assert "`g_last_fault`" in ctx.by_rule["naming-globals"][0].message
    assert {f.message.split("`")[1] for f in ctx.by_rule["naming-variables"]} == {"outBuf", "byteCount"}
    assert ctx.by_rule["format"] and {f.severity for f in ctx.findings} == {"info"}
    assert ctx.metrics["style"]["c"]["formatter"] == "learned"


@needs("clang-format")
def test_code_in_the_learned_style_gets_no_comment(world):
    _, ctx = world(OLD, {"src/good.c": old_c(77)}, tools=(style.code_style, clang_format))
    assert not ctx.findings and ctx.notes == ["", ""]


@needs("clang-format")
def test_the_team_wins_over_the_repository_and_the_code(world):
    own = {"c": {"functions": "PascalCase", "indent": "2", "off": ["globals"]}, "rules": [{"name": "No printf", "pattern": r"\bprintf\(", "message": "Use LOG_INF.", "paths": "src/**"}]}
    new = 'int read_frame(void)\n{\n  int lastValue = 1;\n  printf("x");\n  return lastValue;\n}\nint someGlobal;\n'
    _, ctx = world({**OLD, ".clang-format": "BasedOnStyle: LLVM\nBreakBeforeBraces: Allman\nIndentWidth: 8\n"}, {"src/new.c": new}, own, tools=(style.code_style, clang_format))
    assert set(ctx.by_rule) == {"naming-functions", "naming-variables", "no-printf"}  # the layout is right: two spaces from the team, braces from the repository
    f = ctx.by_rule["naming-functions"][0]
    assert f.severity == "low" and "should be `ReadFrame`: the team's style for functions is `PascalCase`" in f.message
    assert ctx.by_rule["no-printf"][0].message == "Use LOG_INF." and ctx.by_rule["no-printf"][0].line == 4


def test_names_from_before_the_change_are_left_alone(world):
    old = {**OLD, "src/hal.h": "void HAL_StartDone(int BusId);\n"}
    _, ctx = world(old, {"src/new.c": "void HAL_StartDone(int BusId)\n{\n    int MyValue = BusId;\n}\n"})
    assert [f.message.split("`")[1] for f in ctx.findings] == ["MyValue"]


def test_only_changed_lines_count(world):
    _, ctx = world(OLD, {"src/new.c": NEW_C}, changed={"src/new.c": [[6, 6]]})
    assert [f.message.split("`")[1] for f in ctx.findings] == ["byteCount"]


def test_off_and_learning_off(world):
    assert not world(OLD, {"src/new.c": NEW_C}, mode="off")[1].findings
    assert not world(OLD, {"src/new.c": NEW_C}, {"from_code": False})[1].findings


def test_mixed_code_teaches_no_rule(world):
    mixed = {f"m{i}.c": f"int read_part{i}(void)\n{{\n\treturn 0;\n}}\nint WritePart{i}(void)\n{{\n    return 0;\n}}\n" for i in range(30)}
    learned, ctx = world(mixed, {"new.c": "int someName(void)\n{\n  return 0;\n}\n"})
    c = learned["languages"]["c"]
    assert "functions" not in c["values"] and "indent" not in c["values"] and "functions" in c["mixed"]
    assert not ctx.findings


@needs("ruff")
def test_python(world):
    old = {f"pkg/m{i}.py": f"""class ItemStore{i}:
    def read_all{i}(self, item_name{i}):
        found_item{i} = 'one'
        other_item = 'two'
        return found_item{i} + other_item + item_name{i}


def load_item{i}(item_key):
    return {{'key': item_key}}
""" for i in range(30)}
    new = "class base_store(dict):\n    def setUp(self):\n        return self\n\n\ndef LoadThing(itemKey):\n    return {\"key\": itemKey, \"a\": 'b'}\n"
    learned, ctx = world(old, {"pkg/new.py": new}, tools=(style.code_style, ruff))
    p = learned["languages"]["python"]
    assert p["values"]["quotes"]["value"] == "single" and p["formatter"]["use"] and 'quote-style = "single"' in p["formatter"]["config"]
    assert {f.message.split("`")[1] for r, fs in ctx.by_rule.items() if r.startswith("naming") for f in fs} == {"base_store", "LoadThing", "itemKey"}
    assert ctx.by_rule["format"][0].suggestion == "    return {'key': itemKey, 'a': 'b'}"


@needs("ruff")
def test_lint_rules_that_the_code_does_not_follow(world):
    loose = {f"m{i}.py": f"def pick{i}(a):\n    try:\n        a.go()\n    except ValueError:\n        pass\n" for i in range(10)}
    learned, _ = world(loose, {"n.py": "x = 1\n"})
    assert learned["lint"]["ruff/SIM105"] == {"files": 10, "of": 10, "message": learned["lint"]["ruff/SIM105"]["message"]}
    learned, _ = world({**loose, "ruff.toml": "line-length = 100\n"}, {"n.py": "x = 1\n"})
    assert not learned["lint"]


def test_a_layout_no_formatter_keeps_still_gets_its_lines_checked(world):
    odd = {f"o{i}.js": "".join(f"function readPart{i}x{k}(partName{k}) {{\n    var   lastPart{k} = 'a',\n          nextPart = 'b'\n    return  lastPart{k}+nextPart+partName{k} }}\n\n\n" for k in range(12)) for i in range(8)}
    learned, ctx = world(odd, {"n.js": 'function read_part() {\n\tvar last_part = "a"\n\treturn last_part\n}\n' + "// " + "x" * 200 + "\n"})
    js = learned["languages"]["javascript"]
    assert not js["formatter"] or not js["formatter"]["use"]
    assert set(ctx.by_rule) == {"naming-functions", "naming-variables", "indent", "quotes", "line-length"}
    assert ctx.by_rule["indent"][0].message.startswith("2 lines here are not indented with spaces")


def test_what_the_repository_says(tmp_path):
    write(tmp_path, {".editorconfig": "root = true\n[*]\nindent_style = space\nindent_size = 2\n[*.{c,h}]\nindent_style = tab\nmax_line_length = 100\n", ".prettierrc": '{"singleQuote": true, "printWidth": 90}',
                     "pyproject.toml": "[tool.black]\nline-length = 99\n[tool.ruff.lint]\nselect = ['E', 'N']\n", ".clang-tidy": "Checks: readability-identifier-naming\n"})
    assert style.defined(tmp_path, "c").values == {"indent": "tab", "line_length": 100} and style.defined(tmp_path, "c").names
    assert style.defined(tmp_path, "javascript").values == {"indent": "2", "line_length": 90, "quotes": "single"}
    py = style.defined(tmp_path, "python")
    assert py.values["line_length"] == 99 and py.names and py.native and not py.formats


@pytest.mark.parametrize("name,pattern,better", [
    ("ReadFrame", "snake_case", "read_frame"), ("getHTTPUrl", "snake_case", "get_http_url"), ("read_frame", "camelCase", "readFrame"), ("read_frame2", "PascalCase", "ReadFrame2"),
    ("_privateThing", "snake_case", "_private_thing"), ("frameLen", "g_{snake_case}", "g_frame_len"), ("FrameState", "{snake_case}_t", "frame_state_t"), ("maxLen", "UPPER_CASE", "MAX_LEN"), ("x", "/^z/", "")])
def test_renaming(name, pattern, better):
    assert not names.follows(name, pattern) and names.renamed(name, pattern) == better


def test_c_declarations():
    src = """#ifndef A_H
#define A_H
#define A_MAX 3
extern int other_thing;
typedef void (*done_cb)(int code);
struct node { int inner; };
ZTEST(suite, first) { int in_test = 1; }
static const int table[] = {1};
static int *counter, spare = 2;
int main(int argc, char **argv) { for (int idx = 0;;) { struct node *cur; } }
int proto(int a);
#endif
"""
    got = {(k, n) for k, n, _ in names.declared("c", "a.c", src)}
    assert got == {("constants", "A_MAX"), ("types", "done_cb"), ("tags", "node"), ("variables", "in_test"), ("globals", "counter"), ("globals", "spare"), ("functions", "main"), ("variables", "argc"), ("variables", "argv"), ("variables", "idx"), ("variables", "cur")}

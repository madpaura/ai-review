"""The names a file declares, and the patterns they follow."""
from __future__ import annotations

import ast
import re
import warnings
from collections import Counter
from collections.abc import Iterator

import tree_sitter as ts

# What can be named, and how a comment says it.
KINDS = {"functions": "Function", "types": "Type", "tags": "Struct, union or enum tag", "variables": "Variable", "globals": "Global variable", "constants": "Constant"}
CASES = {"snake_case": r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*", "camelCase": r"[a-z][a-zA-Z0-9]*", "PascalCase": r"[A-Z][a-zA-Z0-9]*",
         "UPPER_CASE": r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*", "Module_PascalCase": r"[A-Z][a-zA-Z0-9]*(?:_[A-Z0-9][a-zA-Z0-9]*)*"}
SLOT = re.compile(r"\{(" + "|".join(CASES) + r")\}")
Named = tuple[str, str, int]  # kind, name, line

_parsers: dict[str, ts.Parser] = {}


def parser(grammar: str) -> ts.Parser:
    if grammar not in _parsers:
        mod = __import__("tree_sitter_typescript" if grammar in ("typescript", "tsx") else f"tree_sitter_{grammar}")
        fn = f"language_{grammar}" if grammar in ("typescript", "tsx") else "language"
        _parsers[grammar] = ts.Parser(ts.Language(getattr(mod, fn)()))
    return _parsers[grammar]


# ---- patterns ----------------------------------------------------------------------------------
# A pattern is a case (snake_case), a case with something around it (g_{snake_case}), or /a regular expression/.

def split(pattern: str) -> tuple[str, str, str] | None:
    """What stands before the case, the case, and what stands after. None for a regular expression."""
    if pattern in CASES:
        return "", pattern, ""
    m = SLOT.search(pattern)
    return (pattern[:m.start()], m[1], pattern[m.end():]) if m else None


def follows(name: str, pattern: str) -> bool:
    if pattern.startswith("/"):
        return re.search(pattern.strip("/"), name) is not None
    parts = split(pattern)
    if not parts:
        return True
    a, case, b = parts
    core = name if a.startswith("_") else name.lstrip("_")  # a leading underscore marks something private, in any style
    return re.fullmatch(re.escape(a) + CASES[case] + re.escape(b), core if b.endswith("_") else core.rstrip("_")) is not None


def renamed(name: str, pattern: str) -> str:
    """The same words, written as the pattern wants them. Empty if that cannot be told."""
    parts = split(pattern)
    if not parts:
        return ""
    a, case, b = parts
    lead = name[:len(name) - len(name.lstrip("_"))] if not a.startswith("_") else ""
    core = name.strip("_").removeprefix(a.lstrip("_")).removesuffix(b)
    words = [w for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", core) if w]
    joined = []
    for w in words:  # digits stay with the word before them
        if w.isdigit() and joined:
            joined[-1] += w
        else:
            joined.append(w)
    if not joined or joined[0][0].isdigit():
        return ""
    low, big = [w.lower() for w in joined], [w[0].upper() + w[1:].lower() for w in joined]
    new = {"snake_case": "_".join(low), "UPPER_CASE": "_".join(low).upper(), "PascalCase": "".join(big), "camelCase": low[0] + "".join(big[1:]), "Module_PascalCase": big[0] + ("_" + "".join(big[1:]) if big[1:] else "")}[case]
    out = lead + a + new + b
    return out if out != name and follows(out, pattern) else ""


def usual(names: list[str]) -> dict | None:
    """The pattern most of these names follow, with its share. None if there are too few to tell."""
    names = [n for n in names if len(n.strip("_")) > 2]
    if len(names) < 12:
        return None
    a = b = ""
    for found, side in ((Counter(m[0] for n in names if (m := re.match(r"[a-z]{1,2}_(?=.)", n))), "a"), (Counter(m[0] for n in names if (m := re.search(r"(?<=.)_(t|e|s|st|type)$", n))), "b")):
        if found and found.most_common(1)[0][1] >= 0.9 * len(names):
            if side == "a":
                a = found.most_common(1)[0][0]
            else:
                b = found.most_common(1)[0][0]
    fits = {}
    for case in CASES:
        p = f"{a}{{{case}}}{b}" if a or b else case
        good = [n for n in names if follows(n, p)]
        # A single word such as "init" fits several cases, so it takes names that tell them apart.
        clear = sum(1 for n in good if sum(follows(n, f"{a}{{{c}}}{b}") for c in CASES if c != "Module_PascalCase") <= 1)
        fits[p] = (len(good), clear)
    wide = next(p for p in fits if "Module_PascalCase" in p)
    best = max((p for p in fits if p != wide), key=lambda p: fits[p])
    if fits[best][0] < 0.9 * len(names) and fits[wide][0] >= 0.9 * len(names):
        best = wide  # it covers two of the others, so it counts only where neither is enough
    if fits[best][1] < 5:
        return None
    against = [n for n, _ in Counter(n for n in names if not follows(n, best)).most_common(5)]
    return {"value": best, "share": round(fits[best][0] / len(names), 3), "seen": len(names), "against": against}


# ---- declarations --------------------------------------------------------------------------------

def declared(lang: str, path: str, text: str) -> list[Named]:
    try:
        if lang == "python":
            return list(_python(text))
        if lang == "javascript":
            return list(_script(path, text))
        return list(_c(lang, text))
    except (SyntaxError, ValueError, RecursionError):
        return []


def _text(n: ts.Node) -> str:
    return n.text.decode("utf-8", "replace")


def _walk(root: ts.Node, enter) -> Iterator[Named]:
    """Depth first. `enter` gets a node and where it stands, yields names, and returns where its children stand."""
    stack = [(root, "")]
    while stack:
        n, at = stack.pop()
        inner = yield from enter(n, at)
        stack += [(c, inner) for c in reversed(n.children)]


def _name(d: ts.Node | None) -> tuple[ts.Node | None, bool]:
    """The identifier inside a C declarator, and whether it declares a function."""
    func = False
    while d is not None and d.type not in ("identifier", "type_identifier", "field_identifier"):
        if d.type in ("qualified_identifier", "destructor_name", "operator_name", "template_function"):
            return None, func
        func |= d.type == "function_declarator"
        if d.type == "parenthesized_declarator":
            func = False  # a pointer to a function
            d = next(iter(d.named_children), None)
        else:
            d = d.child_by_field_name("declarator") or (next(iter(d.named_children), None) if d.type == "reference_declarator" else None)
    return d, func


def _c(lang: str, text: str) -> Iterator[Named]:
    cpp = lang == "cpp"

    def say(kind: str, n: ts.Node | None):
        if n is not None and not n.is_missing:
            yield kind, _text(n), n.start_point[0] + 1

    def enter(n: ts.Node, at: str):
        t = n.type
        if t == "function_definition":
            d, func = _name(n.child_by_field_name("declarator"))
            whole = n.child_by_field_name("declarator")
            # Without a type it is a constructor or a macro.
            if func and n.child_by_field_name("type") and not whole.has_error:
                yield from say("functions", d)
            return "function"
        if t == "type_definition" and not n.has_error:
            for d in n.children_by_field_name("declarator"):
                yield from say("types", _name(d)[0])
        elif t in ("struct_specifier", "union_specifier", "enum_specifier", "class_specifier") and n.child_by_field_name("body"):
            tag = n.child_by_field_name("name")
            if tag is not None and tag.type == "type_identifier":
                yield from say("types" if cpp else "tags", tag)
            return "type"
        elif t == "alias_declaration":
            yield from say("types", n.child_by_field_name("name"))
        elif t == "enumerator" or t == "preproc_def" and n.child_by_field_name("value"):
            yield from say("constants", n.child_by_field_name("name"))
        elif t == "declaration" and not n.has_error and at != "type":
            head = [_text(c) for c in n.children if c.type in ("storage_class_specifier", "type_qualifier")]
            if "extern" not in head and not (at == "" and ("const" in head or "constexpr" in head)):  # constants are named in more than one way
                for d in n.children_by_field_name("declarator"):
                    name, func = _name(d)
                    if not func:
                        yield from say("variables" if at == "function" else "globals", name)
        elif t == "parameter_declaration" and at == "parameters":
            yield from say("variables", _name(n.child_by_field_name("declarator"))[0])
        elif t == "parameter_list" and at == "function":
            return "parameters"
        elif t in ("lambda_expression", "compound_statement"):  # a block without a function is the body of a macro such as ZTEST(suite, name)
            return "function"
        return at

    yield from _walk(parser(lang).parse(text.encode()).root_node, enter)


def _python(text: str) -> Iterator[Named]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        tree = ast.parse(text)
    stack: list[tuple[ast.AST, str]] = [(tree, "")]
    while stack:
        n, at = stack.pop()
        inner = at
        if isinstance(n, ast.ClassDef):
            yield "types", n.name, n.lineno
            inner = "derived" if n.bases else "class"  # a derived class may have to use the names of its base
        elif isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef):
            if at != "derived" and not (n.name.startswith("__") and n.name.endswith("__")):
                yield "functions", n.name, n.lineno
            inner = "function"
            for a in [*n.args.posonlyargs, *n.args.args, *n.args.kwonlyargs, *(x for x in (n.args.vararg, n.args.kwarg) if x)]:
                yield "variables", a.arg, a.lineno
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and at == "function":
            yield "variables", n.id, n.lineno
        stack += [(c, inner) for c in ast.iter_child_nodes(n)]


FUNCTIONS = ("arrow_function", "function_expression", "function", "generator_function")


def grammar(path: str) -> str:
    return "tsx" if path.endswith(".tsx") else "typescript" if path.endswith(".ts") else "javascript"


def _script(path: str, text: str) -> Iterator[Named]:
    markup = path.endswith("x")  # in .jsx and .tsx a function in PascalCase is a component

    def func(n: ts.Node | None):
        if n is not None and not (markup and _text(n)[:1].isupper()):
            yield "functions", _text(n), n.start_point[0] + 1

    def enter(n: ts.Node, at: str):
        t, name = n.type, n.child_by_field_name("name")
        if t in ("function_declaration", "generator_function_declaration"):
            yield from func(name)
            return "function"
        if t == "method_definition":
            if at != "derived" and name is not None and name.type == "property_identifier" and _text(name) != "constructor":
                yield from func(name)
            return "function"
        if t in ("class_declaration", "abstract_class_declaration", "interface_declaration", "type_alias_declaration", "enum_declaration"):
            if name is not None:
                yield "types", _text(name), name.start_point[0] + 1
            return "derived" if any(c.type == "class_heritage" for c in n.children) else at
        if t == "variable_declarator" and name is not None and name.type == "identifier":
            value = n.child_by_field_name("value")
            if value is not None and value.type in FUNCTIONS:
                yield from func(name)
            elif at == "function":
                yield "variables", _text(name), name.start_point[0] + 1
        elif t in FUNCTIONS:
            return "function"
        elif t == "identifier" and n.parent.type in ("formal_parameters", "required_parameter", "optional_parameter") and (n.parent.type == "formal_parameters" or n.parent.child_by_field_name("pattern") == n):
            yield "variables", _text(n), n.start_point[0] + 1
        return at

    yield from _walk(parser(grammar(path)).parse(text.encode()).root_node, enter)

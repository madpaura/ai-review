"""Source files to graph nodes, using tree-sitter."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import PurePosixPath

import tree_sitter as ts

EXT = {".c": "c", ".h": "c", ".cc": "cpp", ".cpp": "cpp", ".cxx": "cpp", ".hpp": "cpp", ".hh": "cpp", ".py": "python",
       ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript", ".cjs": "javascript", ".ts": "typescript", ".tsx": "tsx", ".go": "go", ".java": "java"}

FUNCS = {"function_definition", "function_declaration", "method_definition", "method_declaration", "constructor_declaration"}
TYPES = {"struct_specifier", "union_specifier", "enum_specifier", "class_specifier", "class_definition", "class_declaration",
         "interface_declaration", "enum_declaration", "type_alias_declaration", "type_spec"}
CALLS = {"call_expression", "call", "method_invocation", "object_creation_expression", "new_expression"}
IMPORTS = {"preproc_include", "import_statement", "import_from_statement", "import_declaration"}


@dataclass
class Parsed:
    kind: str
    name: str
    line: int
    end_line: int
    signature: str
    body: str
    refs: list[str] = field(default_factory=list)


def language(path: str) -> str | None:
    return EXT.get(PurePosixPath(path).suffix.lower())


@lru_cache
def _parser(lang: str) -> ts.Parser:
    import importlib
    mod = importlib.import_module("tree_sitter_typescript" if lang in ("typescript", "tsx") else f"tree_sitter_{lang}")
    fn = {"typescript": "language_typescript", "tsx": "language_tsx"}.get(lang, "language")
    return ts.Parser(ts.Language(getattr(mod, fn)()))


def _text(n: ts.Node) -> str:
    return n.text.decode("utf-8", "replace")


def _name(n: ts.Node) -> str:
    named = n.child_by_field_name("name")
    if named:
        return _text(named)
    d = n.child_by_field_name("declarator")
    while d is not None:  # C: pointer_declarator > function_declarator > identifier
        inner = d.child_by_field_name("declarator")
        if inner is None:
            return _text(d).split("::")[-1] if d.type in ("identifier", "field_identifier", "qualified_identifier", "destructor_name") else ""
        d = inner
    return ""


def _callee(n: ts.Node) -> str:
    f = n.child_by_field_name("function") or n.child_by_field_name("name") or n.child_by_field_name("constructor") or n.child_by_field_name("type")
    m = re.search(r"([A-Za-z_]\w*)\s*$", _text(f)) if f else None
    return m[1] if m else ""


def parse(path: str, source: str) -> list[Parsed]:
    """The first entry is always the file itself; its refs are the files it includes."""
    lang = language(path)
    data = source.encode()
    lines = source.split("\n")
    top = Parsed("file", path, 1, len(lines), "", "")
    out = [top]
    if not lang:
        return out
    stack: list[tuple[ts.Node, Parsed | None]] = [(_parser(lang).parse(data).root_node, None)]
    while stack:
        n, owner = stack.pop()
        inner = owner
        if n.type in FUNCS or n.type in TYPES or n.type in ("preproc_function_def", "variable_declarator"):
            value = n.child_by_field_name("value")
            arrow = n.type == "variable_declarator" and value is not None and value.type in ("arrow_function", "function_expression")
            is_def = arrow or n.type != "variable_declarator" and (n.type not in ("struct_specifier", "union_specifier", "enum_specifier", "class_specifier") or n.child_by_field_name("body"))
            name = _name(n) if is_def else ""
            if name:
                body = n.child_by_field_name("body") or (value.child_by_field_name("body") if arrow else None)
                head = data[n.start_byte: body.start_byte if body else n.end_byte].decode("utf-8", "replace")
                kind = "macro" if n.type.startswith("preproc") else "type" if n.type in TYPES else "function"
                inner = Parsed(kind, name, n.start_point[0] + 1, n.end_point[0] + 1, " ".join(head.split())[:400], _text(n)[:6000])
                out.append(inner)
        elif n.type in CALLS:
            c = _callee(n)
            if c and owner and c not in owner.refs:
                owner.refs.append(c)
        elif n.type in IMPORTS:
            for m in re.finditer(r'["<]([^">]+)[">]|(?:from|import)\s+([\w.]+)', _text(n)):
                top.refs.append(m[1] or m[2].replace(".", "/"))
        elif n.type == "type_identifier" and owner and owner.kind == "function":
            t = _text(n)
            if t not in owner.refs:
                owner.refs.append(t)
        stack += [(c, inner) for c in reversed(n.children)]
    return out

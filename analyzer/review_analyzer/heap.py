"""Heap mistakes along the paths of one function: no check for failure, a leak on an early return, use after free.

The usual analyzers know malloc and need code that compiles. This knows the allocators of an RTOS and needs neither.
"""
from __future__ import annotations

import re

from .cmodel import C_EXT, Func, flat
from .common import Ctx, Finding
from .races import program

PAIRS = {"malloc": "free", "calloc": "free", "strdup": "free", "k_malloc": "k_free", "k_calloc": "k_free", "k_aligned_alloc": "k_free", "pvPortMalloc": "vPortFree", "pvPortCalloc": "vPortFree",
         "rt_malloc": "rt_free", "rt_calloc": "rt_free", "os_malloc": "os_free", "os_zalloc": "os_free", "mbedtls_calloc": "mbedtls_free", "lv_malloc": "lv_free"}
FILLS = re.compile(r"^(mem(cpy|set|move)|str(n?cpy|n?cat|l?cpy)|sn?printf|snprintk|vsnprintk?)$")
LOOKS = re.compile(r"^(mem(cpy|set|move|cmp)|str\w+|v?sn?printf|v?snprintk|printf|printk|LOG_\w+|NET_\w+|shell_\w+|PR\w*|__ASSERT\w*|assert|ARG_UNUSED|sizeof)$")


def heap_paths(ctx: Ctx):
    if not ctx.files(*C_EXT):
        return "no C or C++ changes"
    p = program(ctx)
    pairs = dict(PAIRS)
    for x in ctx.config.get("checks", {}).get("allocators") or []:
        a, _, b = " ".join(x.replace(",", " ").split()).partition(" ")
        if b:
            pairs[a] = b.split()[0]
    for f in p.funcs.values():
        if f.path in ctx.changed:
            Walk(ctx, f, pairs).go()
    return p.note()


def either(lines: list[str]) -> dict[int, dict[int, int]]:
    """For each line inside `#if`: {line of the `#if`: which of its branches}."""
    out, open_ = {}, []
    for n, ln in enumerate(lines, 1):
        if m := re.match(r"\s*#\s*(if|el|endif)", ln):
            if m[1] == "if":
                open_.append([n, 0])
            elif open_ and m[1] == "el":
                open_[-1][1] += 1
            elif open_:
                open_.pop()
        if open_:
            out[n] = {a: b for a, b in open_}
    return out


class Walk:
    """State of a pointer: ('new', line) not checked yet, ('ok', line) allocated and ours, ('null', line), ('freed', line). Absent: not known."""

    def __init__(self, ctx: Ctx, f: Func, pairs: dict[str, str]):
        self.ctx, self.f, self.pairs, self.frees = ctx, f, pairs, set(pairs.values())
        self.freed_at = [(it[2][0].text, it[3]) for it in flat(f.body) if it[0] == "call" and it[1] in self.frees and it[2]]
        self.where = either((ctx.root / f.path).read_text("utf-8", "replace").split("\n")) if self.freed_at else {}
        self.said: set[tuple[str, int]] = set()

    def go(self) -> None:
        self.block(self.f.body, {})

    def report(self, rule: str, severity: str, message: str, ln: int, fix: str, freed: int = 0) -> None:
        if freed and any(self.where.get(ln, {}).get(k, v) != v for k, v in self.where.get(freed, {}).items()):
            return  # `#if` and its `#else` are never both compiled
        lost = any(a <= ln <= b for a, b in self.ctx.unchecked.get(self.f.path, ()))
        if (lost or self.ctx.touches(self.f.path, ln)) and (rule, ln) not in self.said:
            self.said.add((rule, ln))
            self.ctx.add(Finding("heap-paths", rule, "memory", severity, message, self.f.path, ln, fix=fix, always=True))

    def block(self, items: list, st: dict) -> tuple[dict, bool]:
        for i, it in enumerate(items):
            kind = it[0]
            if kind == "call":
                self.call(items, i, st)
            elif kind == "acc":
                self.access(items, i, st)
            elif kind == "ret":
                self.leaves(st, it[1])
                return st, False
            elif kind == "end":
                return st, False
            elif kind == "if":
                st = self.branch(it, st)
                if st is None:
                    return {}, False
            elif kind == "loop":
                self.test(it[1], st)
                inside, go = self.block(it[2], dict(st))
                st = {k: v for k, v in st.items() if inside.get(k) == v} if go else {k: v for k, v in st.items() if v[0] != "freed" or inside.get(k) == v}
            elif kind == "scope":
                st, go = self.block(it[2], st)
                if not go:
                    return st, False
        return st, True

    def branch(self, it: tuple, st: dict) -> dict | None:
        test = it[4] if len(it) > 4 else ""
        self.test(it[1], st)
        yes, no = dict(st), dict(st)
        for x, (state, ln) in st.items():
            if state not in ("new", "ok"):
                continue
            v = re.escape(x)
            null = re.search(rf"!\s*{v}\b(?!\s*(->|\[|\.|\())|\b{v}\s*==\s*(NULL|0|nullptr)\b|\bNULL\s*==\s*{v}\b", test)
            real = not null and re.search(rf"(?<![\w>.]){v}\b(?!\s*(->|\[|\.|\())", test)
            if null:
                no[x] = ("ok", ln) if "&&" not in test else (state, ln)
                yes[x] = ("ok" if "||" in test else "null", ln)
            elif real:
                yes[x] = ("ok", ln)
                no[x] = ("ok" if "&&" in test else "null", ln)
        a, go_a = self.block(it[2], yes)
        b, go_b = self.block(it[3], no) if it[3] else (no, True)
        if not it[1] and not it[3]:  # a case of a switch
            return {k: v for k, v in st.items() if a.get(k) == v}
        if not go_a and not go_b:
            return None
        if not go_a or not go_b:
            return b if go_b else a
        return {k: a[k] for k in a if k in b and a[k][0] == b[k][0]}

    def test(self, items: list, st: dict) -> None:
        for i, it in enumerate(items):
            if it[0] == "acc":
                self.access(items, i, st, True)
            elif it[0] == "call":
                self.call(items, i, st)

    def call(self, items: list, i: int, st: dict) -> None:
        name, args, ln = items[i][1], items[i][2], items[i][3]
        if name in self.frees and args and args[-1].base and not args[-1].path and not args[-1].addr:
            x = args[-1].base
            if st.get(x, ("",))[0] == "freed":
                self.report("double-free", "high", f"`{x}` is freed again here. It was already freed at line {st[x][1]}, so the heap is corrupted.", ln, "Free it once, and set the pointer to NULL after that.", st[x][1])
            st[x] = ("freed", ln)
            return
        if name in self.pairs:
            nxt = items[i + 1] if i + 1 < len(items) else None
            if nxt and nxt[0] == "init" and nxt[2] == ln or nxt and nxt[0] == "acc" and nxt[3] == "w" and not nxt[2]:
                st[nxt[1]] = ("new", nxt[2] if nxt[0] == "init" else nxt[4])
            return
        for a in args:
            if a.base not in st or a.path:
                continue
            state, at = st[a.base]
            if state == "freed" and not a.addr:
                self.report("use-after-free", "high", f"`{a.base}` was freed at line {at} and is used here.", ln, "Take what you need from it before it is freed.", at)
                del st[a.base]
            elif state == "new" and a is args[0] and FILLS.match(name):
                self.unchecked(a.base, at, ln, st)
            elif a.addr or not LOOKS.match(name):
                del st[a.base]  # someone else may own it now

    def access(self, items: list, i: int, st: dict, test: bool = False) -> None:
        _, x, path, mode, ln, *_ = items[i]
        if x not in st:
            return
        state, at = st[x]
        if not path and mode != "r":
            before = items[i - 1] if i else None
            if not (before and before[0] == "call" and before[1] in self.pairs):
                del st[x]
        elif path:
            if state == "new":
                self.unchecked(x, at, ln, st)
            elif state == "freed":
                self.report("use-after-free", "high", f"`{x}` was freed at line {at} and is read here.", ln, "Take what you need from it before it is freed.", at)
                del st[x]
        elif not test and not self.handed(items, i, x) and state != "freed":
            del st[x]  # stored or returned

    @staticmethod
    def handed(items: list, i: int, x: str) -> bool:
        """This read is an argument of a call, which comes next and is judged there."""
        return any(it[0] == "call" and any(a.base == x and not a.path for a in it[2]) for it in items[i + 1:i + 12])

    def unchecked(self, x: str, at: int, ln: int, st: dict) -> None:
        self.report("unchecked-allocation", "high", f"`{x}` comes from an allocation at line {at} that can fail, and it is used here without a check for NULL.", ln,
                    f"Check it first:\n```c\nif ({x} == NULL) {{\n\treturn -ENOMEM;\n}}\n```")
        st[x] = ("ok", at)

    def leaves(self, st: dict, ln: int) -> None:
        for x, (state, at) in list(st.items()):
            if state in ("ok", "new") and any(t == x and n > ln for t, n in self.freed_at):
                self.report("leak-on-return", "high", f"`{self.f.name}` returns here without freeing `{x}` from line {at}. That memory leaks.", ln, f"Free `{x}` before this return, or jump to the code that does.")

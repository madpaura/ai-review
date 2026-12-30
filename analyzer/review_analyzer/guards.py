"""What a change takes away, and small slips around pointers: a check or a lock that is gone, a pointer kept after free, a wait with no end."""
from __future__ import annotations

import difflib
import re

from .cmodel import C_EXT, Func, Program, flat, read_file
from .common import Ctx, Finding, run
from .flow import lock_key, pairs_in
from .races import program

PLACE = r"[A-Za-z_]\w*(?:(?:->|\.)\w+|\[[^\[\]]+\])*"
NULL = re.compile(rf"^!\s*({PLACE})$|^({PLACE})\s*[!=]=\s*(?:NULL|nullptr|0)$|^(?:NULL|nullptr|0)\s*[!=]=\s*({PLACE})$|^({PLACE})$")
RANGE = re.compile(rf"^({PLACE})\s*(?:[<>]=?)\s*(.+)$")
SMALL = {"uint8_t": 1, "int8_t": 1, "char": 1, "bool": 1, "u8_t": 1, "uint16_t": 2, "int16_t": 2, "short": 2}
WIDE = {"uint16_t": 2, "int16_t": 2, "uint32_t": 4, "int32_t": 4, "int": 4, "unsigned": 4, "size_t": 4, "long": 4, "uint64_t": 8, "int64_t": 8, "float": 4, "double": 8, "enum": 4}


def guards(ctx: Ctx):
    files = ctx.files(*C_EXT)
    if not files:
        return "no C or C++ changes"
    p = program(ctx)
    for path in files:
        text = (ctx.root / path).read_text("utf-8", "replace")
        lines = text.split("\n")
        before = {}
        if ctx.base is not None and (ctx.base / path).is_file() and not (ctx.base / path).is_symlink():
            were = read_file(ctx.base, path).funcs
            both = [f.name for f in were]
            before = {f.name: f for f in were if both.count(f.name) == 1}  # C++ may have several of one name
        old = (ctx.base / path).read_text("utf-8", "replace").split("\n") if before else []
        attributes(ctx, path, old, lines)
        directives(ctx, path, lines)
        unknown_names(ctx, p, path, lines)
        moved = {x for f in p.funcs.values() if f.path == path and before and f.name not in before for x, _ in tested(f)}  # into new functions
        for f in p.funcs.values():
            if f.path != path:
                continue
            body = lines[f.line - 1:f.end]
            if f.name in before:
                was = before[f.name]
                if old[was.line - 1:was.end] == body:
                    continue
                check_removed(ctx, f, body, was, moved)
                lock_removed(ctx, p, f, was)
            kept_after_free(ctx, f)
            maybe_unset(ctx, f)
            casts(ctx, f, body)
            looks_inside(ctx, f)
            endless_wait(ctx, f, body)
            released_twice(ctx, p, f)
            short_sum(ctx, f, body)
    return p.note()


# ---- reading conditions ----------------------------------------------------------------------

def ifs(items: list):
    for it in items:
        if it[0] == "if":
            if len(it) > 4:
                yield it
            yield from ifs(it[2]); yield from ifs(it[3])
        elif it[0] in ("loop", "scope"):
            yield from ifs(it[2])


def atoms(cond: str) -> list[str]:
    out = []
    for part in re.split(r"&&|\|\|", " ".join(cond.split())):
        part = part.strip()
        while part and (part.count("(") != part.count(")") or (part[0] == "(" and part[-1] == ")")):
            if part.count("(") > part.count(")") or part[0] == "(":
                if part[0] != "(":
                    break
                part = part[1:-1] if part[-1] == ")" and part.count("(") == part.count(")") else part[1:]
            elif part[-1] == ")":
                part = part[:-1]
            else:
                break
            part = part.strip()
        out.append(part)
    return out


def tested(f: Func) -> dict[tuple[str, str], str]:
    """What the function's conditions test: {(expression, "null", "low" or "high"): the test as written}."""
    out: dict[tuple[str, str], str] = {}
    for it in ifs(f.body):
        for a in atoms(it[4]):
            if m := NULL.match(a):
                x = m[1] or m[2] or m[3] or m[4]
                out.setdefault((x, "null"), a)
                if a.endswith("0"):
                    out.setdefault((x, "low"), a)
            elif m := RANGE.match(a):
                out.setdefault((m[1], "low" if re.fullmatch(r"\d[uU]?", m[2]) else "high"), a)
                if re.fullmatch(PLACE, m[2]):
                    out.setdefault((m[2], "high"), a)
    return out


# ---- what is gone ----------------------------------------------------------------------------

def check_removed(ctx: Ctx, f: Func, body: list[str], was: Func, moved: set[str]) -> None:
    now, shown = tested(f), re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m[0]), "\n".join(body), flags=re.S)
    conds = " ".join(it[4] for it in ifs(f.body)) + " ".join(re.findall(r"\w*(?:ASSERT|assert)\w*\s*\([^;]*;", shown))
    said = 0
    for (x, kind), test in tested(was).items():
        if (x, kind) in now or x in moved or x.isupper() or said >= 3:
            continue
        v = re.escape(x)
        if re.search(rf"\w\s*\([^()]*(?<![\w>.]){v}(?![\w\[]|->|\.)", conds):
            continue  # a function checks it now
        if kind == "high" and re.search(rf"\b(?:for|while)\s*\([^{{}}]*(?<![\w>.]){v}\s*<", shown):
            continue  # a loop counts it up to a limit
        came = re.findall(rf"(?<![\w>.]){v}\s*=\s*(?!=)(&?)", shown)
        if kind == "null" and came and all(came):
            continue  # it is an address now
        use = rf"(?<![\w>.]){v}\s*(?:->|\[)|\*\s*{v}(?!\w)" if kind == "null" else rf"\[[^\]\n]*(?<![\w>.]){v}(?!\w)[^\]\n]*\]|(?<![\w>.]){v}\s*-\s*\w|\bmem(?:cpy|set|move)\s*\([^;\n]*(?<![\w>.]){v}(?!\w)"
        if kind == "low" and re.search(r"[!=]=\s*0$", test):
            use = rf"(?<![\w>.]){v}\s*-\s*\w"  # zero is a fine index
        m = re.search(use, shown.split("{", 1)[-1]) if "{" in shown else None
        if not m:
            continue
        at = f.line + shown.split("{", 1)[0].count("\n") + shown.split("{", 1)[-1].count("\n", 0, m.start())
        said += 1
        ctx.add(Finding("guards", "check-removed", "static", "medium", f"This change removes the check `{test[:80]}`, and `{x}` is still used here"
                        + (" as a pointer." if kind == "null" else " as an index or a length."), f.path, at, always=True,
                        fix=f"Keep the check, or say in the code why `{x}` is always valid here."))


def lock_removed(ctx: Ctx, p: Program, f: Func, was: Func) -> None:
    a, b = [it for it in flat(was.body) if it[0] == "call"], [it for it in flat(f.body) if it[0] == "call"]
    had, has = pairs_in({it[1] for it in a}), {it[1] for it in b}
    for take, give in had.items():
        takes = [i for i, it in enumerate(a) if it[1] == take]
        gives = [i for i, it in enumerate(a) if it[1] == give]
        if give in has or not takes:
            continue
        if gives[0] < takes[0]:  # it let go of the lock around a call
            inside = [it[1] for it in a[gives[0] + 1:takes[-1]] if it[1] and not re.match(r"LOG_|NET_|__ASSERT", it[1])]
            c = next((it for it in b if it[1] in inside), None)
            if c:
                ctx.add(Finding("guards", "lock-kept-over-call", "static", "medium", f"`{c[1]}` was called with the lock released by `{give}`. Now it is called with the lock held, which hangs if it takes the lock as well.",
                                f.path, c[3], always=True, fix=f"Release the lock around the call, as before, or make sure that nothing below `{c[1]}` takes it."))
            continue
        if take in has or pairs_in(has):
            continue
        callers = p.callers_of(f.key)
        if callers and all(held for *_, held in callers):
            continue
        inner = {c[1] for it in b if (g := p.callee(f, it[1])) for c in flat(g.body) if c[0] == "call"}
        if take in inner or inner & set(pairs_in(inner)):
            continue  # a helper takes it now
        under = {it[1:3] for it in flat(was.body) if it[0] == "acc" and it[3] != "r" and a[takes[0]][3] <= it[4] <= a[gives[-1]][3]}
        shared = next((it for it in flat(f.body) if it[0] == "acc" and it[3] != "r" and it[1:3] in under and (it[1] not in f.locals and it[1] not in f.params or "->" in it[2])), None)
        if shared:
            key = lock_key(a[takes[0]]).lstrip("&")
            ctx.add(Finding("guards", "lock-removed", "static", "medium", f"`{f.name}` no longer takes {f'`{key}`' if key else 'the lock'} with `{take}`, and it still writes `{shared[1]}{shared[2].replace('->*', '')}`.",
                            f.path, shared[4], always=True, fix="Keep the lock, or make sure that every caller holds it."))


ATTRIBUTE = re.compile(r"\b(?:__aligned\s*\([^)]*\)|alignas\s*\([^)]*\)|__attribute__\s*\(\((?:[^()]|\([^()]*\))*\)\)|volatile|__packed|__nocache(?:_noinit)?|__noinit|__dtcm\w*|__itcm\w*|_Atomic)(?=\W|$)")
PLACES = re.compile(r"aligned(?:__)?\s*(?:\([^)]*\))?|section(?:__)?\s*\([^)]*\)|packed|noinit|persistent")


def attributes(ctx: Ctx, path: str, old: list[str], new: list[str]) -> None:
    """The same declaration as before, without its alignment, `volatile` or section."""
    if not old:
        return
    squeeze = lambda t: re.sub(r"\s+", "", ATTRIBUTE.sub("", t))  # noqa: E731
    gone = {squeeze(ln): ATTRIBUTE.findall(ln) for ln in set(old) - set(new) if ATTRIBUTE.search(ln) and re.search(r"\w\s*(?:\[[^\]]*\])*\s*(?:=.*)?[;,]?\s*$", ATTRIBUTE.sub("", ln))}
    for n, ln in enumerate(new, 1):
        if not ctx.touches(path, n) or squeeze(ln) not in gone:
            continue
        around = " ".join(new[max(0, n - 2):n + 1])  # it may have moved to a line of its own
        lost = [a for a in gone[squeeze(ln)] if a not in around and not (a.startswith("__attribute__") and all(x in around for x in PLACES.findall(a)))]
        if lost and len(squeeze(ln)) > 6:
            why = {"volatile": "The compiler may now keep the value in a register, so a change by an interrupt or the hardware is not seen."}.get(lost[0], "Hardware such as DMA may depend on it." if "align" in lost[0] else "Its place or layout in memory changes.")
            ctx.add(Finding("guards", "attribute-removed", "embedded", "medium", f"This change removes `{lost[0]}` from the declaration. {why}", path, n, fix="Put it back, or say in the code why it is not needed any more."))


# ---- slips -----------------------------------------------------------------------------------

def kept_after_free(ctx: Ctx, f: Func) -> None:
    calls = [it for it in flat(f.body) if it[0] == "call" and it[1]]
    for it in ifs(f.body):
        for a in atoms(it[4]):
            m = NULL.match(a)
            x = m and next(g for g in m.groups() if g)
            if not x or "->" not in x and "." not in x or a.startswith("!") or "==" in a:
                continue
            own = f.locals.get(re.split(r"->|\.", x)[0])
            if own is not None and not own.pointer and own.type and "->" not in x:
                continue  # it ends with the function
            for c in flat(it[2]):
                if not (c[0] == "call" and re.search(r"free", c[1], re.I) and c[2] and c[2][-1].text == x):
                    continue
                arg = c[2][-1]
                rest = [i for i in flat(f.body) if i[0] == "acc" and i[1] == arg.base and i[2] == arg.path and i[3] != "r"]
                whole = any(re.search(r"free", k[1], re.I) and k[2] and k[2][-1].base == arg.base and not k[2][-1].path or k[1] == "memset" and k[2] and k[2][0].base == arg.base for k in calls)
                lost = any(s <= c[3] <= e for s, e in ctx.unchecked.get(f.path, ()))
                if not rest and not whole and (lost or ctx.touches(f.path, c[3])):
                    ctx.add(Finding("guards", "pointer-kept-after-free", "memory", "high", f"`{x}` is freed but keeps its old value. The next `{a}` is true, so it is used or freed again.", f.path, c[3], always=True,
                                    fix=f"Clear it:\n```c\n{x} = NULL;\n```"))


def maybe_unset(ctx: Ctx, f: Func) -> None:
    """A local without a first value that only one side of an `if` sets, and that is read right after it."""
    plain = {n for n, v in f.locals.items() if not v.init and v.dims is None and not re.search(r"struct|union", v.text)}

    def mentions(items: list) -> set[str]:
        return {it[1] for it in flat(items) if it[0] in ("acc", "init")} | {it[1].base for it in flat(items) if it[0] == "addr"} | {a.base for it in flat(items) if it[0] == "call" for a in it[2]}

    def sets(items: list) -> set[str]:
        out = set()
        for it in flat(items):
            if it[0] == "acc" and it[3] == "w" and not it[2] or it[0] == "init":
                out.add(it[1])
            elif it[0] == "addr":
                out.add(it[1].base)
            elif it[0] == "call":
                out |= {a.base for a in it[2] if a.addr or it[1].isupper()}  # a macro can set what it is given
        return out

    def leaves(items: list) -> bool:
        return any(it[0] in ("ret", "end") or it[0] == "if" and it[3] and leaves(it[2]) and leaves(it[3]) or it[0] == "call" and re.search(r"assert|panic|fatal|unreachable|k_oops", it[1], re.I) for it in items)

    def walk(items: list, seen: set[str]) -> None:
        known = set(seen)  # set or used before, so this `if` only changes it
        maybe: dict[str, tuple[int, str]] = {}
        for it in items:
            if it[0] == "if" and len(it) > 4:
                first = re.split(r"&&|\|\|", it[4])[0]
                for x in [x for x in maybe if x in mentions(it[1]) and not re.search(rf"\b{x}\b", first)]:
                    known.add(x); del maybe[x]  # what stands before it in the condition may guard it
                known |= sets(it[1])
                for x in [x for x in maybe if any(i[0] == "acc" and i[1] == x for i in it[1])]:
                    say(x, maybe.pop(x), next(i[4] for i in it[1] if i[0] == "acc" and i[1] == x))
                one, two = sets(it[2]), sets(it[3])
                gone, gone2 = leaves(it[2]), bool(it[3]) and leaves(it[3])
                for x in (one ^ two) & plain - known:
                    if not gone and not gone2 and x not in maybe and "#" not in it[4]:
                        maybe[x] = (it[5], it[4])
                    else:
                        known.add(x)
                known |= one & two
                words = set(re.findall(r"[A-Za-z_]\w+", it[4]))
                for x in [x for x, (_, c) in maybe.items() if c != it[4] and words & set(re.findall(r"[A-Za-z_]\w+", c))]:
                    known.add(x); del maybe[x]  # the two conditions may go together
            elif it[0] in ("loop", "scope", "if"):
                known |= sets([it])
                for x in known & set(maybe):
                    del maybe[x]
            elif it[0] == "acc" and it[1] in maybe:
                x = it[1]
                if it[3] == "r":
                    say(x, maybe[x], it[4])
                known.add(x); del maybe[x]
            else:
                known |= sets([it])
                for x in known & set(maybe):
                    del maybe[x]
        seen = set(seen)
        for it in items:
            if it[0] == "if":
                seen |= mentions(it[1])
                walk(it[2], seen); walk(it[3], seen)
            elif it[0] in ("loop", "scope"):
                walk(it[2], seen)
            seen |= mentions([it])

    def say(x: str, at: tuple[int, str], ln: int) -> None:
        if ctx.touches(f.path, at[0], ln) or ctx.touches(f.path, f.locals[x].line):
            ctx.add(Finding("guards", "maybe-unset", "memory", "medium", f"`{x}` gets a value only when `{at[1].strip('() ')[:80]}` holds (line {at[0]}). Otherwise this reads whatever was on the stack.", f.path, ln, always=True,
                            fix=f"Give `{x}` a value where it is declared, or add the missing `else`."))

    walk(f.body, set())


def casts(ctx: Ctx, f: Func, body: list[str]) -> None:
    for n, ln in enumerate(body, f.line):
        if not ctx.touches(f.path, n):
            continue
        ln = re.sub(r"\b(?:un)?signed\s+(?=(?:char|short|int|long)\b)", "", ln)
        if m := re.search(r"\*\s*\(\s*(?:const\s+)?(?:unsigned\s+)?(?:char|uint8_t|int8_t)\s*\*\s*\)\s*&\s*(\w+)\s*(?:\+=|-=|\+\+|=)", ln):
            v = f.locals.get(m[1])
            if m[1] in f.types or v is not None and v.pointer:
                ctx.add(Finding("guards", "changes-one-byte-of-pointer", "memory", "high", f"This changes the lowest byte of the pointer `{m[1]}` and not the pointer. It wraps after 256 bytes and then points at other memory.",
                                f.path, n, fix=f"Move the pointer itself:\n```c\n{m[1]} = (char *){m[1]} + n;\n```"))
        for m in re.finditer(r"\(\s*(?:const\s+|volatile\s+)*(enum|\w+)(?:\s+\w+)?\s*\*\s*\)\s*&\s*(\w+)\b(?!\s*(?:\[|->|\.))", ln):
            v = f.locals.get(m[2])
            small = v is not None and not v.pointer and v.dims is None and SMALL.get(v.type.split()[-1] if v.type else "")
            if small and WIDE.get(m[1], 0) > small:
                ctx.add(Finding("guards", "pointer-to-smaller-variable", "memory", "high", f"`{m[2]}` has {small} byte{'s' if small > 1 else ''}, but the cast says that {WIDE[m[1]]} can be written there. The rest lands on its neighbours on the stack.",
                                f.path, n, fix=f"Declare `{m[2]}` with the type that the function expects, and convert the value afterwards."))


def looks_inside(ctx: Ctx, f: Func) -> None:
    for it in ifs(f.body):
        parts = atoms(it[4])
        if "||" not in it[4] or not ctx.touches(f.path, it[5], it[5] + it[4].count("\n")):
            continue
        whole = {m[1] or m[2] for a in parts if (m := NULL.match(a))}
        for a in parts:
            m = re.match(r"^\*\s*(\w+)\s*==\s*NULL$|^!\s*\*\s*(\w+)$", a)
            x = m and (m[1] or m[2])
            if x and x in f.params and x not in whole and whole & set(f.params):
                ctx.add(Finding("guards", "null-check-reads-pointer", "memory", "high", f"`{a}` reads through `{x}`, which is itself never checked. A NULL `{x}` crashes here, and an empty `*{x}` is refused.", f.path, it[5],
                                fix=f"Check the pointer:\n```c\n{x} == NULL\n```"))


def endless_wait(ctx: Ctx, f: Func, body: list[str]) -> None:
    if re.search(r"(^|/)tests?/", f.path):
        return

    def loops(items):
        for it in items:
            if it[0] == "loop":
                yield it
                yield from loops(it[2])
            elif it[0] == "if":
                yield from loops(it[2]); yield from loops(it[3])
            elif it[0] == "scope":
                yield from loops(it[2])
    for it in loops(f.body):
        _, test, inside, endless, ln = it[:5]
        shown = body[ln - f.line] if ln - f.line < len(body) else ""
        if endless or not shown.lstrip().startswith(("while", "} while")) or not ctx.touches(f.path, ln, ln + 1) or re.search(r"timeout|retr|cycle|elapsed|count|tick|\+\+|--", shown, re.I):
            continue
        flag = any(i[0] == "call" and re.search(r"Is|is_|READ|read|status|flag|busy|ready|pending", i[1]) or i[0] == "acc" and re.search(r"(->|\.)[A-Z][A-Z0-9]+", i[2]) for i in test)
        still = all(i[0] == "call" and re.search(r"nop|relax|barrier|busy_wait|dog", i[1], re.I) or i[0] == "asm" for i in flat(inside)) and not any(i[0] == "acc" and i[3] != "r" for i in test)
        if flag and still:
            ctx.add(Finding("guards", "wait-without-timeout", "embedded", "low", "This waits forever if the hardware never sets the flag, for example after a fault or when the clock is off.", f.path, ln, always=True,
                            fix="Give up after a time that is longer than the hardware can need, and return an error."))


def directives(ctx: Ctx, path: str, lines: list[str]) -> None:
    for n, ln in enumerate(lines, 1):
        if ctx.touches(path, n) and re.match(r"\s*#\s*(elif|if)\s*(?://.*|/\*.*)?$", ln):
            ctx.add(Finding("guards", "directive-without-condition", "build", "high", f"`{ln.strip()}` has no condition, so this branch does not compile when it is reached.", path, n, fix="Use `#else`, or add the condition."))


def unknown_names(ctx: Ctx, p: Program, path: str, lines: list[str]) -> None:
    """A call to a function that is nowhere in the repository, while one with almost the same name is."""
    calls = {}
    for f in p.funcs.values():
        if f.path == path:
            for it in flat(f.body):
                if it[0] == "call" and len(it[1]) > 6 and it[1].islower() and not it[1].startswith("__") and ctx.touches(path, it[3]) and it[1] not in f.locals and it[1] not in f.params:
                    calls.setdefault(it[1], it[3])
    if not calls or len(calls) > 200:
        return
    text = "\n".join(lines)
    for name, ln in calls.items():
        if len(re.findall(rf"\b{name}\b", text)) > 1:
            continue
        r = run(["grep", "-rlwF", "--include=*.[chS]", "--include=*.cpp", "--include=*.hpp", "--include=*.inc", "-m1", "-e", name, "."], ctx.root, 60)
        if r.code == 1 or r.out.split() == [f"./{path}"]:
            stem = name.rsplit("_", 2)[-2] + "_" + name.rsplit("_", 1)[-1] if name.count("_") > 1 else name[-8:]
            near = run(["grep", "-rhowE", "--include=*.[ch]", rf"\w*{re.escape(stem)}", "."], ctx.root, 60).out.split()
            best = difflib.get_close_matches(name, set(near) - {name}, 1, 0.92)
            if best and abs(len(best[0]) - len(name)) < 3:  # a vendor library that is not in the repository has other names
                ctx.add(Finding("guards", "unknown-function", "build", "high", f"`{name}` is not defined or declared anywhere in this repository. `{best[0]}` is.", path, ln, fix=f"Check the name. It was probably meant to be `{best[0]}`."))


def released_twice(ctx: Ctx, p: Program, f: Func) -> None:
    """A second unlock on a straight path, with no lock in between."""
    pairs = {b: a for a, b in pairs_in({it[1] for it in flat(f.body) if it[0] == "call"}).items() if not a.startswith(("k_sem", "osSem", "irq_lock", "__disable_irq", "rt_hw_", "cli", "noInterrupts"))}
    if "xSemaphoreGive" in pairs and not any(re.match(r"xSemaphoreCreateMutex", it[1]) for g in p.funcs.values() for it in flat(g.body) if it[0] == "call"):
        del pairs["xSemaphoreGive"]  # a semaphore may be given more often than taken

    perhaps: set[tuple[str, str]] = set()  # released in one branch only
    taken: set[tuple[str, str]] = set()  # an unlock before the first lock belongs to something else, such as a watchdog

    def walk(items: list, free: dict[tuple[str, str], int]) -> dict:
        for it in items:
            if it[0] == "call":
                for b, a in pairs.items():
                    key = (b, lock_key(it))
                    if it[1] in (a, b):
                        perhaps.discard(key)
                    if it[1] == a:
                        taken.add(key)
                        free = {k: v for k, v in free.items() if k != key}
                    elif it[1] == b:
                        if key in free and ctx.affects(f.path, it[3]):
                            ctx.add(Finding("guards", "released-twice", "static", "high", f"`{b}` runs again here, but `{key[1] or 'the lock'}` was already released at line {free[key]} and not taken since.", f.path, it[3], always=True,
                                            fix=f"Take the lock again with `{a}` before this, or remove one of the two."))
                        free = {**free, key: it[3]} if key in taken else free
            elif it[0] == "if":
                sure = {k: v for k, v in free.items() if k not in perhaps}  # two conditions may exclude each other
                one, two = walk(it[2], dict(sure)), walk(it[3], dict(sure))
                stop, stop2 = quits(it[2]), bool(it[3]) and quits(it[3])
                free = two if stop else one if stop2 else {k: v for k, v in {**one, **two}.items() if k in one and k in two or k not in free}
                if not stop and not stop2:
                    perhaps.update(free.keys() - (one.keys() & two.keys()))
            elif it[0] in ("loop", "scope"):
                inside = walk(it[2], dict(free))
                free = {k: v for k, v in free.items() if k in inside}
        return free

    if pairs:
        walk(f.body, {})


def quits(items: list) -> bool:
    return any(it[0] in ("ret", "end") for it in items)


def short_sum(ctx: Ctx, f: Func, body: list[str]) -> None:
    small = {n: v.type for n, v in f.locals.items() if not v.pointer and v.dims is None and v.type in ("uint16_t", "uint8_t", "u16_t", "unsigned short")}
    for n, ln in enumerate(body, f.line):
        m = re.search(r"\b(\w+)\s*=\s*(?:sys_(?:le|be)16_to_cpu|sys_get_(?:le|be)16|(?:lwip_)?ntohs|[lb]e16toh|__REV16|__builtin_bswap16|net_buf(?:_simple)?_pull_(?:le|be)16)\s*\([^;]*\)\s*\+\s*[^;]+;", ln)
        if m and m[1] in small and ctx.touches(f.path, n):
            ctx.add(Finding("guards", "length-sum-overflow", "security", "high", f"The 16-bit length comes from outside, and the sum does not fit into `{m[1]}` ({small[m[1]]}) when it is near 65535. A wrapped, small length passes the checks after it.", f.path, n,
                            fix="Add in a wider type, or check for overflow and drop the packet."))

"""Data shared between interrupts, tasks and the main loop without protection."""
from __future__ import annotations

import difflib
import re
from collections import Counter, defaultdict

from .cmodel import C_EXT, Access, Program
from .common import Ctx, Finding

WAIT = {"r": "reads", "w": "writes", "rmw": "changes"}


def program(ctx: Ctx) -> Program:
    if not hasattr(ctx, "_program"):
        ctx._program = Program(ctx)
        lost_protection(ctx, ctx._program)
    return ctx._program


PROTECTION = re.compile(r"lock|irq|critical|mutex|_sem_|cache|barrier|volatile|atomic|_d[ms]b|interrupt", re.I)


CHECKS = re.compile(r"\b(if|goto|return)\b|free\s*\(|\bassert|__ASSERT|=\s*NULL\b", re.I)


def lost_protection(ctx: Ctx, p: Program) -> None:
    """Remember the functions where the change removes a lock, a barrier or the like, since nothing may be left there to point at."""
    if ctx.base is None:
        return
    for path in ctx.files(*C_EXT):
        old = ctx.base / path
        if not old.is_file() or old.is_symlink():
            continue
        a, b = old.read_text("utf-8", "replace").split("\n"), (ctx.root / path).read_text("utf-8", "replace").split("\n")
        spans = [(f.line, f.end) for m in p.files if m.path == path for f in m.funcs]
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
            if tag not in ("delete", "replace"):
                continue
            was, now = code(a[i1:i2]), code(b[j1:j2])
            for pattern, into in ((PROTECTION, ctx.unguarded), (CHECKS, ctx.unchecked)):
                if len(pattern.findall(was)) > len(pattern.findall(now)):
                    into.setdefault(path, []).extend(s for s in spans if s[0] <= j1 + 1 <= s[1])


def code(lines: list[str]) -> str:
    return re.sub(r"/\*.*?\*/|//[^\n]*|^\s*\*[^\n]*", "", "\n".join(lines), flags=re.S | re.M)


def data_races(ctx: Ctx):
    if not ctx.files(*C_EXT):
        return "no C or C++ changes"
    p = program(ctx)
    if not p.isr and len(p.task) < 2:
        return "no interrupt handlers and no RTOS tasks found; name yours under Interrupts, tasks and DMA"
    multi = p.cfg.get("multi_core", False)
    word = int(p.cfg.get("atomic_bytes", 4))

    # Who touches what, from which kind of context, holding which locks.
    by: dict[tuple[str, str], dict[str, list[Access]]] = defaultdict(lambda: defaultdict(list))
    entries: dict[str, dict[str, str]] = defaultdict(dict)  # context -> function -> a root that leads there

    def collect(label: str, roots: set[str], startup: bool) -> None:
        for k, held in p.reach(roots, startup).items():
            f = p.funcs[k]
            entries[label][f.name] = f.name
            skip = p.before_loop(f) if startup else 0
            for a in p.accesses(f):
                at = a.call[1] if a.call else a.line
                if a.var[0] != "$" and at >= skip:
                    by[a.var, a.path][label].append(Access(**{**a.__dict__, "locks": a.locks | held}))

    for kind in ("IRQ", "FIQ"):
        collect(kind, {k for k, v in p.isr.items() if v == kind}, False)
    collect("main", {k for k in p.plain if not STARTUP_ROOT.search(p.funcs[k].name)}, True)
    for k in p.task:
        collect(f"task {p.task[k]}", {k}, True)

    # A task that starts another one has usually finished with the shared data by then.
    starts = {(f"task {p.task[k]}", f"task {p.task[g]}") for k in p.task for r in p.reach({k}) for g in p.started.get(r, ())}
    fix = Fix(p)
    for (key, path), sides in sorted(by.items()):
        v = p.kind_of(key, path)
        if v is None or v.atomic or v.const or "[?]" in path or (v.dims and v.dims != [None]):
            continue  # an element at an unknown index may not be the same one
        if KERNEL_OBJECT.match(p.resolve(v.type)) or SELF_GUARDED.search(path):
            continue  # it is made for sharing
        shown = "data->" + path[1:] if key[0] == "@" else key.split(":")[-1].replace("::", ".") + path if ":" in key and "::" not in key else key.split(":", 1)[-1].split("::")[-1] + path
        size = p.size(v)
        wide = size is not None and size > word and not v.dims
        found = None
        for kind in ("IRQ", "FIQ"):
            theirs = sides.get(kind, [])
            mine = [a for label, accs in sides.items() if label not in ("IRQ", "FIQ") for a in accs]
            if theirs and mine:
                found = against_isr(p, shown, v, kind, theirs, mine, wide, size, multi, fix)
            if found:
                break
        found = found or (between_tasks(shown, sides, starts, wide, size, multi, fix) if key[0] != "@" else None)
        if found:
            rule, sev, msg, advice, spots = found
            spot = next(((f, ln) for f, ln in spots if ctx.touches(f, ln)), None) or next(((f, ln) for f, ln in spots if ctx.affects(f, ln)), None)
            if spot is None and ctx.touches(v.path, v.line):
                spot = (v.path, v.line)
            if spot is None and (at_call := unguarded_call(ctx, p, spots)):
                spot, msg = at_call, msg + " This change calls it without the lock."
            if spot:
                ctx.add(Finding("data-races", rule, "embedded", sev, msg, *spot, fix=advice, data={"variable": shown}, always=True))
    ctx.metrics["contexts"] = {"interrupts": len(p.isr), "tasks": len(p.task), "files": len(p.files)}
    return p.note()


def unguarded_call(ctx: Ctx, p: Program, spots: list) -> tuple[str, int] | None:
    """The change removed a lock around a call to the function that touches the data."""
    for f in p.funcs.values():
        if any(path == f.path and f.line <= ln <= f.end for path, ln in spots):
            for k, ln, held in p.callers_of(f.key):
                if not held and any(a <= ln <= b for a, b in ctx.unguarded.get(p.funcs[k].path, ())):
                    return p.funcs[k].path, ln
    return None


KERNEL_OBJECT = re.compile(r"(k_|z_|_|sys_|atomic|onoff_|gpio_callback|ring_buf|net_buf|pm_|rtio|mpsc)\w*$|\w*(spinlock|mutex|sem|Semaphore|Queue)\w*$")
SELF_GUARDED = re.compile(r"(lock|sem|mutex|sync|work|queue|fifo|msgq|timer)(\.|$)")
STARTUP_ROOT = re.compile(r"(^|_)(init|setup)(_|$)|(?<=[a-z0-9])(Init|Setup)(?![a-z])")


def safe(locks: frozenset, kind: str, multi: bool) -> bool:
    if "isr" in locks:
        return True
    if kind == "FIQ":
        return "fiq" in locks and not multi
    if any(x == "crit" or x.startswith("spin") for x in locks):
        return True
    return "irq" in locks and not multi


def places(a: Access) -> list[tuple[str, int]]:
    return [(a.file, a.line)] + ([a.call] if a.call else [])


def at(a: Access) -> str:
    f, ln = (a.call or (a.file, a.line))
    return f"`{a.func}` ({f}:{ln})"


def against_isr(p: Program, shown: str, v, kind: str, theirs: list[Access], mine: list[Access], wide: bool, size, multi: bool, fix: Fix):
    writes = [a for a in theirs if a.mode != "r"]
    bare = [a for a in mine if not safe(a.locks, kind, multi)]
    if not bare:
        return None
    who = "a fast interrupt (FIQ)" if kind == "FIQ" else "an interrupt"
    why = excuse(bare, kind, multi)
    lose = next((a for a in bare if a.mode == "rmw"), None)
    if lose and writes:
        w = next((a for a in writes if a.detail != "const"), None)
        other = w or writes[0]
        return ("lost-update", "high" if w else "medium",
                f"`{shown}` is changed in {at(lose)} and also in {at(other)}, which runs in {who}. The change here is a read, a modification and a write. "
                f"If the interrupt comes in between, its update is lost.{why}{hint(mine, kind, multi)}", fix.wrap(shown, kind, lose), spots(bare, "rmw") + spots(writes))
    counts = [a for a in writes if a.mode == "rmw"]
    if counts:
        for a in bare:
            if a.mode == "w" and a.detail == "const" and any(b.mode == "r" and b.func == a.func and b.file == a.file and b.line <= a.line and a.line - b.line < 15 and b is not a for b in bare):
                return ("lost-update", "medium", f"{at(a)} reads `{shown}` and then clears it, while {at(counts[0])} counts it up in {who}. An interrupt between the two is never counted.{why}{hint(mine, kind, multi)}",
                        fix.wrap(shown, kind, a, take=True), [(a.file, a.line)] + spots(counts))
    if wide:
        reads = [a for a in bare if a.mode == "r"]
        rereads = Counter((a.file, a.func) for a in reads)
        reads = [a for a in reads if not a.polled and rereads[a.file, a.func] < 2]
        torn = (reads[0], writes[0]) if reads and writes else next(((a, b) for a in bare if a.mode == "w" for b in theirs if b.mode == "r"), None)
        if torn:
            mine_, other = torn
            return ("torn-access", "high", f"`{shown}` is {size} bytes, so the processor needs more than one step to {'read' if mine_.mode == 'r' else 'write'} it in {at(mine_)}. {at(other)} {WAIT[other.mode]} it in {who}, "
                    f"which can leave a value that is half old and half new.{why}{hint(mine, kind, multi)}", fix.wrap(shown, kind, mine_, copy=mine_.mode == "r"), spots(bare) + spots(writes or theirs))
    return stale(shown, v, bare, writes, who)


def stale(shown: str, v, readers: list[Access], writers: list[Access], who: str):
    spin = next((a for a in readers if a.polled and a.mode == "r"), None)
    if spin and writers and not v.volatile:
        return ("missing-volatile", "high", f"{at(spin)} waits in a loop for `{shown}`, which {at(writers[0])} changes in {who}. It is not `volatile`, so the compiler may read it once and loop forever.",
                f"```c\nvolatile {v.type} {v.name};\n```", spots(readers) + spots(writers))
    return None


def between_tasks(shown: str, sides: dict[str, list[Access]], starts: set, wide: bool, size, multi: bool, fix: Fix):
    tasks = {k: v for k, v in sides.items() if k.startswith("task ")}
    for one, accs in tasks.items():
        for two, others in tasks.items():
            if one == two or (one, two) in starts or (two, one) in starts:
                continue
            for a in accs:
                if a.mode != "rmw" and not (wide and a.mode == "r"):
                    continue
                b = next((b for b in others if b.mode != "r" and not shared(a.locks, b.locks, multi)), None)
                if b is None or (b.detail == "const" and a.mode == "rmw"):
                    continue
                if a.mode == "rmw":
                    return ("lost-update", "high" if b.mode == "rmw" else "medium", f"`{shown}` is changed in {at(a)} by {one} and in {at(b)} by {two}, with no lock in common. If one task preempts the other halfway, an update is lost.",
                            fix.wrap(shown, "task", a), spots(accs, "rmw") + spots(others, "rmw") + places(b))
                return ("torn-access", "high", f"`{shown}` is {size} bytes. {at(a)} reads it in {one} while {at(b)} writes it in {two}, with no lock in common, so the value can be half old and half new.",
                        fix.wrap(shown, "task", a, copy=True), places(a) + places(b))
    return None


def shared(a: frozenset, b: frozenset, multi: bool) -> bool:
    strong = {"crit"} | (set() if multi else {"irq", "sched"})
    return "isr" in a | b or bool(a & b - ({"irq", "sched"} if multi else set())) or bool(not multi and (a | b) & strong)


def spots(accs: list[Access], mode: str = "") -> list[tuple[str, int]]:
    return [x for a in accs if not mode or a.mode == mode for x in places(a)]


def excuse(bare: list[Access], kind: str, multi: bool) -> str:
    held = {x for a in bare for x in a.locks}
    if kind == "FIQ" and held & {"irq", "crit"}:
        return " The lock used here masks IRQ but not FIQ."
    if multi and "irq" in held:
        return " Interrupts are off here, but only on this core."
    if any(x.startswith("mutex") or x == "sched" for x in held):
        return " A mutex or a stopped scheduler does not stop interrupts."
    return ""


def hint(mine: list[Access], kind: str, multi: bool) -> str:
    good = next((a for a in mine if safe(a.locks, kind, multi)), None)
    return f" {at(good)} does protect it." if good else ""


class Fix:
    """Example code in the style that the project already uses."""

    def __init__(self, p: Program):
        used = Counter()
        for f in p.funcs.values():
            for _, name in ((0, i[1]) for i in calls(f.body)):
                used[name] += 1
        custom = [tuple(x.replace(",", " ").split()[:2]) for x in p.cfg.get("lock_functions", []) if len(x.replace(",", " ").split()) >= 2]
        pairs = [*custom, ("taskENTER_CRITICAL", "taskEXIT_CRITICAL"), ("portENTER_CRITICAL", "portEXIT_CRITICAL"), ("_disable_IRQ_interrupt_", "_enable_IRQ_interrupt_"), ("Xil_ExceptionDisable", "Xil_ExceptionEnable")]
        self.pair = next(((a, b) for a, b in pairs if (a, b) in custom or used[a]), None)
        self.avr = used["cli"] > 0 and not used["__disable_irq"]
        self.r = any(used[n] for n in ("_disable_IRQ_interrupt_", "Xil_ExceptionDisable", "XScuGic_Connect", "vimInit", "GIC_EnableIRQ"))
        self.multi = p.cfg.get("multi_core", False)

    def wrap(self, shown: str, kind: str, a: Access, take: bool = False, copy: bool = False) -> str:
        if self.multi:
            return "Hold a spinlock that every core uses, with interrupts off on this core, around the whole access."
        body = f"copy = {shown};\n{shown} = 0;" if take else f"copy = {shown};" if copy else f"/* the change to {shown} */"
        if kind == "FIQ":
            pre, post = "uint32_t saved = __get_CPSR();\n__disable_fiq();", "__set_CPSR(saved);"
        elif self.pair:
            pre, post = f"{self.pair[0]}();", f"{self.pair[1]}();"
        elif self.avr:
            pre, post = "uint8_t saved = SREG;\ncli();", "SREG = saved;"
        elif self.r:
            pre, post = "uint32_t saved = __get_CPSR();\n__disable_irq();", "__set_CPSR(saved);"
        else:
            pre, post = "uint32_t saved = __get_PRIMASK();\n__disable_irq();", "__set_PRIMASK(saved);"
        return f"Keep the {'other task' if kind == 'task' else 'interrupt'} out for the length of the access, and no longer:\n```c\n{pre}\n{body}\n{post}\n```"


def calls(items):
    from .cmodel import flat
    return (i for i in flat(items) if i[0] == "call")

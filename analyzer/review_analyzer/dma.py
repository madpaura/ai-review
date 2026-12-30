"""Buffers shared with DMA: cache maintenance, cache lines, barriers and lifetime.

Cortex-M7, M55 and M85, Cortex-R and Cortex-A have a data cache that DMA does not see. The cache rules run only for those.
"""
from __future__ import annotations

import difflib
import re
from collections import defaultdict
from dataclasses import dataclass

from .cmodel import BARRIER, C_EXT, Arg, Func, Program, Var, flat, join, read_file
from .common import Ctx, Finding
from .embedded import find_regions
from .races import program

CACHED = re.compile(r"-mcpu=cortex-(m7|m55|m85|r\d+|a\d+)|-mcpu=Cortex-(M7|M55|M85|R\d+|A\d+)|--cpu[= ]?Cortex-(M7|M55|M85|R\d+|A\d+)|-mv7R", re.I)
CACHED_CODE = re.compile(r"\b(SCB_EnableDCache|L1C_EnableCaches|_cacheEnable_|_dCacheEnable_|Xil_DCacheEnable|sys_cache_data_enable)\s*\(")
WIDE_LINE = re.compile(r"cortex-?(r52|r82|a\d+)", re.I)
OPS = re.compile(r"cache|DCCMVA|DCIMVA|DCCIMVA|DCCSW|DCISW|DCCISW", re.I)
CLEAN = re.compile(r"clean|flush|writeback|write_back|_wb|DCCMVA|DCCIMVA|DCCSW|DCCISW", re.I)
INVALIDATE = re.compile(r"inv|DCIMVA|DCCIMVA|DCISW|DCCISW", re.I)
NOT_OPS = re.compile(r"icache|instr|enable|disable|branch|tlb|size|is_|get|init|config|_all_ways", re.I)
CP15 = re.compile(r"mcr\s+p15\s*,\s*#?0\s*,\s*[^,]+,\s*c7\s*,\s*c(10|6|14)\s*,\s*#?(\d)|dc\s+(cvac|ivac|civac)", re.I)
CP15_ALL = re.compile(r"mcr\s+p15\s*,\s*#?0\s*,\s*[^,]+,\s*c15\s*,\s*c5\s*,\s*#?0", re.I)
CP15_BARRIER = re.compile(r"\b(dsb|dmb)\b|c7\s*,\s*c10\s*,\s*#?[45]", re.I)
UNCACHED = re.compile(r"no_?n?_?cache|non_?cache|uncache|coherent|\bdma|_dma|dma_|dtcm|itcm|[ab]tcm|ccm|tcm|shared|strongly|descripsection|eth_?dma|oc_?ram_nc", re.I)
ALIGNED = re.compile(r"aligned\s*\(\s*([^()]*(?:\([^()]*\))?[^()]*)\)|__ALIGNED\s*\(([^)]*)\)|alignas\s*\(([^)]*)\)|ALIGN_?(\d+)|(__ALIGN_BEGIN|__aligned|ALIGN\w*)\b")

STARTS = [  # (name, what the DMA does with which argument)
    (re.compile(r"^HAL_\w*TransmitReceive\w*_DMA$|^HAL_\w*TxRx\w*DMA"), (("tx", 1), ("rx", 2))),
    (re.compile(r"^HAL_DMA_Start(_IT)?$"), (("tx", 1), ("rx", 2))),
    (re.compile(r"^dma_reload$"), (("tx", 2), ("rx", 3))),
    (re.compile(r"^HAL_(DAC|TIM|HRTIM|LPTIM)\w*_Start\w*_DMA$|^HAL_\w*(Transmit|Write|Send|OUT_\w*Start|Accumulate)\w*_DMA$"), (("tx", None),)),
    (re.compile(r"^HAL_(ADC|ADCEx|DCMI|DFSDM|MDF)\w*_Start\w*DMA$|^HAL_TIM\w*IC_Start_DMA$|^HAL_\w*(Receive|Read)\w*_DMA$"), (("rx", None),)),
]
ZEPHYR_CONFIG = re.compile(r"(->|\.)(source|dest)_address$")
NOT_A_START = re.compile(r"init|config|setup|callback|handler|irq|isr|clear|flag|enable|disable|stop|abort|wait|busy|status|poll|free|alloc|complete|done|error|remaining|is_|get|cmd$|deinit|addr|count|set_|size", re.I)
WAITS = re.compile(r"wait|poll|take|pend|join|delay|acquire|complete|k_sem|busy|notify|event|stop|abort", re.I)


@dataclass
class Use:
    """One transfer or cache operation on something a function was given or owns."""
    kind: str  # tx, rx, any, clean, inv
    arg: Arg
    line: int
    index: int
    through: str = ""
    vague: bool = False  # an operation on a buffer that cannot be told
    guess: bool = False  # known only by a name such as spi_dma_write


class Dma:
    def __init__(self, p: Program, cfg: dict):
        self.p = p
        self.starts = [(re.compile(rf"^(?:{x})$"), ((d, None),)) for d, k in (("tx", "dma_transmit"), ("rx", "dma_receive")) for x in cfg.get(k, [])] + STARTS
        self.clean = [re.compile(rf"^(?:{x})$") for x in cfg.get("cache_clean", [])]
        self.inval = [re.compile(rf"^(?:{x})$") for x in cfg.get("cache_invalidate", [])]
        self.memo: dict[str, list[Use]] = {}

    def ops(self, name: str) -> set[str]:
        out = {"clean"} if any(r.search(name) for r in self.clean) else set()
        if any(r.search(name) for r in self.inval):
            out.add("inv")
        if not out and OPS.search(name) and not NOT_OPS.search(name):
            out |= {"clean"} if CLEAN.search(name) else set()
            out |= {"inv"} if INVALIDATE.search(name) else set()
        return out

    def uses(self, f: Func, depth: int = 0) -> list[Use]:
        """Transfers and cache operations in this function, including those its callees do with what it passes them."""
        if f.key in self.memo:
            return self.memo[f.key]
        self.memo[f.key] = out = []
        for i, it in enumerate(flat(f.body)):
            if it[0] == "asm":
                m = CP15.search(it[1])
                kinds = {"clean"} if m and (m[1] == "10" and m[2] in ("1", "2") or (m[3] or "").lower() == "cvac") else {"inv"} if m and (m[1] == "6" or (m[3] or "").lower() == "ivac") else {"clean", "inv"} if m and (m[1] == "14" or m[3]) else set()
                if CP15_ALL.search(it[1]):
                    kinds = {"inv"}
                by_line = f.params and m and (m[3] or m[2] in ("1", "3"))  # an address, not a set and way: taken to be the one passed in
                out += [Use(k, Arg(f.params[0], f.params[0]) if by_line else Arg("*"), it[2], i) for k in kinds]
            elif it[0] == "point":
                if self.data(f, it[2]):
                    m = ZEPHYR_CONFIG.search(it[1])
                    out.append(Use(("tx" if m[2] == "source" else "rx") if m else "any", it[2], it[3], i, it[1]))
            elif it[0] == "call" and it[1]:
                name, args, ln = it[1], it[2], it[3]
                kinds = self.ops(name)
                if kinds:
                    hit = next((a for a in args if a.base and self.data(f, a)), Arg("*"))
                    out += [Use(k, hit, ln, i, name, hit.text == "*" and bool(args)) for k in kinds]
                    continue
                g = self.p.callee(f, name)
                inner = self.uses(g, depth + 1) if g and depth < 5 and g.key != f.key else []
                carried = [u for u in inner if u.arg.base in g.params or (u.arg.text == "*" and u.kind in ("clean", "inv"))] if g else []
                for u in carried:
                    if u.arg.text == "*":
                        out.append(Use(u.kind, u.arg, ln, i, name, u.vague))
                        continue
                    n = g.params.index(u.arg.base)
                    if n < len(args) and args[n].base:
                        a = args[n]
                        out.append(Use(u.kind, Arg(a.text, a.base, join(a, u.arg.path) if u.arg.path else a.path, a.addr), ln, i, name, guess=u.guess))
                if not any(u.kind in ("tx", "rx", "any") for u in carried):
                    out += self.start(f, name, args, ln, i)
        return out

    def start(self, f: Func, name: str, args: list[Arg], ln: int, i: int) -> list[Use]:
        for pattern, moves in self.starts:
            if pattern.search(name):
                got = []
                for way, n in moves:
                    a = next((a for a in args if self.data(f, a)), None) if n is None else args[n] if n < len(args) and self.data(f, args[n]) else None
                    if a:
                        got.append(Use(way, a, ln, i, name))
                return got
        if re.search(r"dma", name, re.I) and not NOT_A_START.search(name) and name not in self.p.by_name:  # a guess, so only when the code is not here to tell
            tx, rx = re.search(r"(^|_|[a-z])(tx|transmit|write|send)", name, re.I), re.search(r"(^|_|[a-z])(rx|receive|read|recv)", name, re.I)
            a = next((a for a in args if self.data(f, a)), None)
            if a and bool(tx) != bool(rx):
                return [Use("tx" if tx else "rx", a, ln, i, name, guess=True)]
        return []

    def data(self, f: Func, a: Arg) -> bool:
        """An array, or the address of plain data. Handles and register blocks are not buffers."""
        if not a.base:
            return False
        kind, key, path = self.p.where(f, a.base, a.path)
        if kind == "param":
            return not a.path and not a.addr
        v = f.locals.get(key) if kind == "local" else self.p.kind_of(key, path) if kind == "global" else None
        return bool(v and not HANDLE.search(v.type) and (v.dims or (a.addr and not v.pointer)))


HANDLE = re.compile(r"Handle|TypeDef|_Type\b|Regs?_|Regs?$|Descriptor|Config|cfg|Driver|Device|Resource|Instance", re.I)


def cached(ctx: Ctx, p: Program) -> tuple[bool, int]:
    """Does the part have a data cache, and how long is a line."""
    how, line = p.cfg.get("data_cache", "auto"), int(p.cfg.get("cache_line", 0))
    blob = " ".join(ctx.config.get("build", {}).get("defines") or []) + ctx.config.get("embedded", {}).get("build_command", "")
    n = 0
    for f in ctx.root.rglob("*"):
        named = f.name in ("Makefile", "CMakeLists.txt", "SConstruct", "platformio.ini", "meson.build") or f.suffix in (".mk", ".cmake", ".ewp", ".uvprojx", ".cproject", ".ninja")
        if named and n < 400 and f.is_file() and not f.is_symlink() and f.stat().st_size < 2_000_000:
            blob += f.read_text("utf-8", "replace")
            n += 1
    line = line or (64 if WIDE_LINE.search(" ".join(m[0] for m in CACHED.finditer(blob))) else 32)
    if how != "auto":
        return how == "on", line
    return bool(CACHED.search(blob)) or any(CACHED_CODE.search(f"{i[1]}(") for g in p.funcs.values() for i in flat(g.body) if i[0] == "call"), line


def dma_safety(ctx: Ctx):
    if not ctx.files(*C_EXT):
        return "no C or C++ changes"
    p = program(ctx)
    d = Dma(p, p.cfg)
    uses = {f.key: d.uses(f) for f in p.funcs.values()}
    own_nc = [re.compile(x) for x in p.cfg.get("uncached_sections", [])]
    has_cache, line = cached(ctx, p)
    ram_is_tcm = default_ram_is_tcm(ctx)

    def uncached(v: Var) -> bool:
        attr = v.text.replace(v.name, "").split("=")[0]
        section = re.search(r"section\s*\(\s*\"?([^\")]+)", attr)
        if UNCACHED.search(attr) or any(r.search(attr) for r in own_nc):
            return True
        return ram_is_tcm and not section

    # Everything the whole program does to each buffer.
    touched: dict[str, list[tuple[Func, Use]]] = defaultdict(list)
    whole: dict[str, set[str]] = {"clean": set(), "inv": set()}  # files with an operation on everything, or on a buffer that cannot be told
    for k, us in uses.items():
        f = p.funcs[k]
        for u in us:
            if u.arg.text == "*":
                if d.ops(f.name) and not u.vague and not p.callers_of(k):
                    continue  # a library's "clean everything" that nobody calls
                whole.setdefault(u.kind, set()).add(f.path if u.vague else "")
                continue
            kind, key, _ = p.where(f, u.arg.base, u.arg.path)
            if kind == "global":
                touched[key].append((f, u))
            elif kind == "local" and u.kind in ("tx", "rx"):
                stack_buffer(ctx, f, u, f.locals[key])
    written = {a.var for f in p.funcs.values() for a in p.accesses(f) if a.mode != "r"}
    handed: set[str] = set()  # arrays given to memcpy, snprintf and the like
    for f in p.funcs.values():
        for it in flat(f.body):
            if it[0] == "call" and it[1] and not d.ops(it[1]):
                for a in it[2][:1]:
                    if a.base:
                        handed.add(p.where(f, a.base, a.path)[1])

    if has_cache:
        upkeep_removed(ctx, p, d)
        for key, us in touched.items():
            v = p.vars.get(key)
            if v is None or v.const or v.pointer or key[0] == "@" or uncached(v):
                continue
            check_buffer(ctx, p, d, key, v, us, uses, line, whole, key in written or key in handed)
        for f in p.funcs.values():
            barrier(ctx, p, f, d, {k for k, us in touched.items() if any(u.kind in ("tx", "any") for _, u in us)})
            invalidate_all(ctx, f)
    ctx.metrics["dma"] = {"buffers": sum(1 for us in touched.values() if any(u.kind in ("tx", "rx", "any") for _, u in us)), "cache_line": line if has_cache else 0}
    return p.note()


def upkeep_removed(ctx: Ctx, p: Program, d: Dma) -> None:
    """The change takes a cache clean or invalidate out of code that still does the transfer."""
    if ctx.base is None:
        return
    for path in ctx.files(*C_EXT):
        if not (ctx.base / path).is_file() or (ctx.base / path).is_symlink():
            continue
        def count(funcs):  # noqa: E301
            out: dict[str, dict[str, list[int]]] = {}
            for f in funcs:
                got = out.setdefault(f.name, {"clean": [], "inv": []})
                for it in flat(f.body):
                    if it[0] == "call" and it[1]:
                        for k in d.ops(it[1]):
                            got[k].append(it[3])
            return out
        now_funcs = [f for m in p.files if m.path == path for f in m.funcs]
        was, now = count(read_file(ctx.base, path).funcs), count(now_funcs)
        for f in now_funcs:
            for kind in ("clean", "inv"):
                gone = len(was.get(f.name, {}).get(kind, ())) - len(now[f.name][kind])
                moved = sum(len(x[kind]) for x in now.values()) >= sum(len(x[kind]) for x in was.values())
                dma = [it[3] for it in flat(f.body) if it[0] == "call" and re.search(r"dma", it[1] or "", re.I)] + [it[3] for it in flat(f.body) if it[0] == "point"]
                if gone <= 0 or moved or not dma:
                    continue
                at = next((ln for ln in dma if ctx.touches(path, ln)), None) or min(dma, key=lambda ln: min((abs(ln - b) for b in removed_at(ctx, path)), default=0))
                ctx.add(Finding("dma-safety", "cache-upkeep-removed", "embedded", "high",
                                f"This change removes the cache {'clean' if kind == 'clean' else 'invalidate'} in `{f.name}`, which still uses DMA. "
                                + ("DMA may send old bytes from memory." if kind == "clean" else "The processor may read old bytes after the transfer."), path, at,
                                fix="Keep the call, or make sure that every buffer that gets here is in non-cacheable memory.", always=True))


def removed_at(ctx: Ctx, path: str) -> list[int]:
    a, b = ((r / path).read_text("utf-8", "replace").split("\n") for r in (ctx.base, ctx.root))
    return [j1 + 1 for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if tag in ("delete", "replace")]


def default_ram_is_tcm(ctx: Ctx) -> bool:
    """Ordinary variables land in tightly coupled memory, which is never cached."""
    scripts = sorted(q for q in ctx.root.rglob("*.ld") if ".git" not in q.parts)
    name = ctx.config.get("embedded", {}).get("linker_script")
    if name:
        scripts = [ctx.root / name]
    found = set()
    for q in scripts[:50]:
        if q.is_symlink() or not q.is_file():
            continue
        m = re.search(r"\.bss\b[^{]*\{.*?\}\s*>\s*(\w+)", q.read_text("utf-8", "replace"), re.S)
        if m:
            cfg = {**ctx.config.get("embedded", {}), "linker_script": str(q.relative_to(ctx.root))}
            found.add(next((r.kind == "dtcm" for r in find_regions(ctx.root, cfg) if r.name == m[1]), False))
    return found == {True}


def check_buffer(ctx: Ctx, p: Program, d: Dma, key: str, v: Var, us: list, uses: dict, line: int, whole: dict[str, set[str]], cpu_writes: bool) -> None:
    name = v.name.split("::")[-1]
    decl = [(v.path, v.line)]
    starts = [(f, u) for f, u in us if u.kind in ("tx", "rx")]
    cleans, invs = [(f, u) for f, u in us if u.kind == "clean"], [(f, u) for f, u in us if u.kind == "inv"]
    arg = f"(uint32_t *){name}, sizeof({name})" if v.dims else f"(uint32_t *)&{name}, sizeof({name})"

    def add(rule: str, sev: str, msg: str, fix: str, spots: list) -> None:
        spot = next(((q, ln) for q, ln in spots + decl if ctx.touches(q, ln)), None)
        if spot:
            ctx.add(Finding("dma-safety", rule, "embedded", sev, msg, *spot, fix=fix, data={"variable": name}))

    for f, u in starts:
        here = f"`{f.name}` ({f.path}:{u.line})"
        if u.kind == "tx" and cpu_writes and not whole["clean"] & {"", f.path}:
            if not cleans:
                add("missing-cache-clean", "high", f"{here} sends `{name}` with DMA, but nothing writes the data cache back to memory first. DMA may send old bytes.",
                    f"Before the transfer starts:\n```c\n{maintain(p, 'clean', arg, name, line)}\n```\nOr place the buffer in memory that the MPU marks as non-cacheable.", [(f.path, u.line)])
                break
            mine = [c for g, c in cleans if g is f and c.index < u.index]
            late = write_between(p, f, key, max(c.index for c in mine), u.index) if mine else None
            if late:
                add("missing-cache-clean", "high", f"`{name}` is written again at {f.path}:{late} after its cache clean and before {here} starts the DMA, so the last bytes may not reach memory.",
                    "Move the cache clean to after the last write.", [(f.path, u.line), (f.path, late)])
        if u.kind == "rx" and not whole["inv"] & {"", f.path} and not invs:
            add("missing-cache-invalidate", "high", f"{here} receives into `{name}` with DMA, but nothing invalidates the data cache for it. The processor may read old bytes.",
                f"After the transfer completes and before the first read:\n```c\n{maintain(p, 'inv', arg, name, line)}\n```\nOr place the buffer in memory that the MPU marks as non-cacheable.", [(f.path, u.line)])
            break
    incoming = [(f.path, u.line) for f, u in us if u.kind == "rx" or (u.kind == "inv" and not any(c.index == u.index and g is f for g, c in cleans))]
    if incoming:
        m = ALIGNED.search(v.text)
        want = p.number(next((x for x in m.groups()[:4] if x), "")) if m else None
        if v.type and not m:
            want = 0
        size = p.size(v)
        bad = "not aligned to one" if want is not None and want % line or want == 0 else f"{size} bytes long, which is not a multiple of it" if size and size % line else ""
        if bad:
            whole_size = f"[(({v.dims[0]}) + {line - 1}) & ~{line - 1}]" if v.dims and len(v.dims) == 1 and p.size(Var(**{**v.__dict__, 'dims': None})) == 1 else "".join(f"[{x}]" for x in v.dims or [])
            add("shared-cache-line", "medium", f"DMA writes to `{name}`, and a cache line is {line} bytes. The buffer is {bad}, so invalidating it can also discard a neighbour's latest value.",
                f"Give the buffer its own cache lines, and pad its size to a multiple of {line}:\n```c\n__attribute__((aligned({line}))) {'static ' if v.static else ''}{v.type} {name}{whole_size};\n```", incoming)


def maintain(p: Program, what: str, arg: str, name: str, line: int) -> str:
    """The call to suggest, from the library this project uses."""
    known = {"clean": ["SCB_CleanDCache_by_Addr", "Xil_DCacheFlushRange", "_dcacheWritebackRegion_", "sys_cache_data_flush_range", "L1C_CleanDCacheMVA"],
             "inv": ["SCB_InvalidateDCache_by_Addr", "Xil_DCacheInvalidateRange", "_dcacheInvalidateRegion_", "sys_cache_data_invd_range", "L1C_InvalidateDCacheMVA"]}[what]
    used = {i[1] for f in p.funcs.values() for i in flat(f.body) if i[0] == "call"}
    pick = next((k for k in known if k in used), None)
    if pick is None and any(re.search(r"^Xil_|^XScuGic|^GIC_|^vim[A-Z]|^_disable_IRQ", n) for n in used):
        cp15 = "__set_DCCMVAC" if what == "clean" else "__set_DCIMVAC"
        return f"for (uint32_t a = (uint32_t){name}; a < (uint32_t){name} + sizeof({name}); a += {line}U) {{\n    {cp15}(a);\n}}\n__DSB();"
    pick = pick or known[0]
    if pick.startswith("Xil"):
        arg = arg.replace("(uint32_t *)", "(INTPTR)")
    if pick.startswith("L1C"):
        return f"for (uint32_t a = (uint32_t){name}; a < (uint32_t){name} + sizeof({name}); a += {line}U) {{\n    {pick}((void *)a);\n}}"
    return f"{pick}({arg});"


def write_between(p: Program, f: Func, key: str, a: int, b: int) -> int:
    for i, it in enumerate(flat(f.body)):
        if a < i < b and it[0] == "acc" and it[3] != "r" and p.where(f, it[1], it[2])[1] == key:
            return it[4]
        if a < i < b and it[0] == "call" and it[1] in ("memcpy", "memset", "memmove", "strcpy", "snprintf", "sprintf") and it[2] and p.where(f, it[2][0].base, "")[1] == key:
            return it[3]
    return 0


def stack_buffer(ctx: Ctx, f: Func, u: Use, v: Var) -> None:
    if re.search(r"block(ing)?$|sync$|polled?$", u.through, re.I):
        return
    after = [it for i, it in enumerate(flat(f.body)) if i > u.index]
    if any(it[0] == "wait" or (it[0] == "call" and WAITS.search(it[1] or "")) for it in after):
        return
    if any(it[0] == "wait" for it in flat(f.body)) and WAITS.search(u.through):
        return
    if ZEPHYR_CONFIG.search(u.through) and not any(it[0] == "call" and it[1] in ("dma_start", "dma_config") for it in after):
        return
    spot = next(((f.path, ln) for ln in (u.line, v.line) if ctx.touches(f.path, ln)), None)
    if spot:
        ctx.add(Finding("dma-safety", "dma-on-stack", "embedded", "medium" if u.guess else "high",
                        f"`{v.name}` is a local variable, and `{f.name}` hands it to DMA at line {u.line} and returns without waiting. The transfer goes on in stack memory that other functions now use.", *spot,
                        fix=f"Make the buffer `static` or global, or wait for the transfer to finish before `{f.name}` returns.", data={"variable": v.name}))


START_BIT = re.compile(r"(DMA|MDMA|BDMA|GPDMA)\w*_(EN|ENABLE|CHENREG|START|SWRQ)\b|\w*DMA_?EN\b|\bOWN\b|_OWN\b", re.I)


def shared_with_dma(at: tuple[str, str, str], buffers: set[str]) -> bool:
    return at[0] == "global" and (at[1] in buffers or bool(re.search(r"desc(riptor)?s?$|_desc|desc_|bd_?ring|lli\b", at[1].split(":")[-1], re.I)))


def barrier(ctx: Ctx, p: Program, f: Func, d: Dma, buffers: set[str]) -> None:
    """A buffer or descriptor is written, and the DMA is started through a register with nothing in between."""
    if not ctx.changed.get(f.path):
        return
    source = (ctx.root / f.path).read_text("utf-8", "replace").split("\n")
    last = None  # the latest write to ordinary memory
    for it in flat(f.body):
        if it[0] == "call" and it[1]:
            if BARRIER.match(it[1]) or d.ops(it[1]):
                last = None
            elif it[1] in ("memcpy", "memset", "memmove") and it[2] and it[2][0].base and shared_with_dma(p.where(f, it[2][0].base, ""), buffers):
                last = (it[3], it[2][0].base)
            else:
                g = p.callee(f, it[1])
                if g is None or any(x[0] == "asm" or (x[0] == "call" and (BARRIER.match(x[1] or "") or d.ops(x[1] or ""))) for x in flat(g.body)):
                    last = None
        elif it[0] == "asm" and CP15_BARRIER.search(it[1]):
            last = None
        elif it[0] == "acc" and it[3] != "r":
            kind, key, path = p.where(f, it[1], it[2])
            row = source[it[4] - 1] if it[4] <= len(source) else ""
            starts = START_BIT.search(row) and re.search(r"\|=|(?<![=!<>])=(?!=)", row)
            if starts and last and kind != "global" and not IRQ_ONLY.search(row):
                ln, name = last
                spot = next(((f.path, x) for x in (it[4], ln) if ctx.touches(f.path, x)), None)
                if spot:
                    ctx.add(Finding("dma-safety", "missing-barrier", "embedded", "medium",
                                    f"`{name}` is written at line {ln} and the DMA is started at line {it[4]} with no barrier in between. The write may still be in the write buffer when the DMA reads memory.", *spot,
                                    fix="Put a barrier before the start:\n```c\n__DSB();\n```", data={"variable": name}))
                last = None
            elif path and shared_with_dma((kind, key, path), buffers):
                last = (it[4], it[1])


IRQ_ONLY = re.compile(r"_(TC|HT|TE|DME|FE)IE\b")
ALL = re.compile(r"^(SCB_InvalidateDCache|L1C_InvalidateDCacheAll|Xil_DCacheInvalidate|_dcacheInvalidate_)$")


def invalidate_all(ctx: Ctx, f: Func) -> None:
    for it in flat(f.body):
        if it[0] == "call" and ALL.match(it[1] or "") and not re.search(r"init|start|boot|enable|reset|main|setup|jump", f.name, re.I) and ctx.touches(f.path, it[3]):
            ctx.add(Finding("dma-safety", "invalidate-everything", "embedded", "high",
                            f"`{it[1]}` throws away every change that is still only in the data cache, including data that has nothing to do with this transfer.", f.path, it[3],
                            fix="Invalidate only the buffer, by address and length."))

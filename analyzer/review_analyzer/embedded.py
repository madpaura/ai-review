"""Memory fitment for embedded targets.

Reads the linked ELF (and the base branch's ELF) and answers: how full is each memory region,
what did this change add, what should move in or out of ITCM/DTCM, and is the stack big enough.
"""
from __future__ import annotations

import ast
import csv
import operator
import os
import re
import shutil
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from elftools.elf.elffile import ELFFile

from .common import Ctx, Finding, run

ISR = re.compile(r"^(?!Reset_Handler$).*(_IRQHandler|_Handler|_ISR|_isr)$")
COLD = re.compile(r"(init|setup|config|print|log|dump|assert|error_handler|shell|cli|test|deinit|panic)", re.I)
HOT = re.compile(r"(irq|isr|dma|fast|tick|sched|pid|control_loop|fir|iir|fft|filter|memcpy|memset|crc|dequeue|enqueue)", re.I)
DMA = re.compile(r"dma|(^|_)(rx|tx)_?(buf|buffer|desc|ring)", re.I)


@dataclass
class Region:
    name: str
    origin: int
    length: int
    used: int = 0

    @property
    def kind(self) -> str:
        n = self.name.upper()
        if "ITCM" in n or n in ("TCMI", "ATCM", "CCMI"):
            return "itcm"
        if "DTCM" in n or n in ("TCMD", "BTCM", "CTCM", "CCMRAM", "CCM"):
            return "dtcm"
        return "flash" if re.search(r"FLASH|ROM|NOR", n) else "ram"

    def has(self, addr: int) -> bool:
        return self.origin <= addr < self.origin + self.length


@dataclass
class Sym:
    name: str
    addr: int
    size: int
    func: bool
    region: str = ""
    path: str = ""
    line: int = 0


@dataclass
class Image:
    regions: dict[str, Region]
    syms: dict[str, Sym] = field(default_factory=dict)
    absolutes: dict[str, int] = field(default_factory=dict)


OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.floordiv, ast.LShift: operator.lshift}


def num(text: str) -> int:
    """Linker numbers such as 0x20000000, 128K, 1M or (512 * 1K - 0x200)."""
    plain = re.sub(r"\b(0[xX][0-9a-fA-F]+|\d+)([kKmM])\b", lambda m: f"({m[1]}*{1024 if m[2] in 'kK' else 1024 ** 2})", text.strip())

    def value(n: ast.AST) -> int:
        if isinstance(n, ast.Constant) and type(n.value) is int:
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            return OPS[type(n.op)](value(n.left), value(n.right))
        raise ValueError(f"cannot read the number {text!r}")

    try:
        return value(ast.parse(plain, mode="eval").body)
    except (SyntaxError, ZeroDivisionError, RecursionError):
        raise ValueError(f"cannot read the number {text!r}") from None


def regions_from_ld(text: str) -> list[Region]:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    m = re.search(r"\bMEMORY\s*\{(.*?)\}", text, re.S)
    out = []
    # Zephyr writes several regions on one line, so a length also ends where the next region starts.
    for r in re.finditer(r"([\w.]+)\s*(?:\([^)]*\))?\s*:\s*(?:ORIGIN|org|o)\s*=\s*([^,]+),\s*(?:LENGTH|len|l)\s*=\s*([^\n]+?)(?=\s*(?:\n|$|[A-Za-z_][\w.]*\s*(?:\([^)]*\))?\s*:))", m[1] if m else ""):
        try:
            out.append(Region(r[1], num(r[2]), num(r[3])))
        except ValueError:
            continue
    # Zephyr's FLASH and RAM may be the ITCM and DTCM under a second name. IDT_LIST never reaches the chip.
    tcm = {(r.origin, r.length) for r in out if r.kind in ("itcm", "dtcm")}
    return [r for r in out if r.name != "IDT_LIST" and (r.kind in ("itcm", "dtcm") or (r.origin, r.length) not in tcm)]


def find_regions(root: Path, cfg: dict) -> list[Region]:
    if cfg.get("regions"):
        return [Region(r["name"], num(str(r["origin"])), num(str(r["length"]))) for r in cfg["regions"]]
    made = root / Path(cfg.get("elf", "")).parent / "linker.cmd"  # Zephyr generates its linker script next to the ELF
    names = [cfg["linker_script"]] if cfg.get("linker_script") else [str(made.relative_to(root))] if made.is_file() else sorted(str(p.relative_to(root)) for p in root.rglob("*.ld") if ".git" not in p.parts)
    for n in names:
        found = regions_from_ld((root / n).read_text("utf-8", "replace"))
        if found:
            return found
    return []


def load(elf_path: Path, regions: list[Region], root: Path) -> Image:
    img = Image({r.name: Region(r.name, r.origin, r.length) for r in regions})

    def at(addr: int) -> Region | None:
        return next((r for r in img.regions.values() if r.has(addr)), None)

    with elf_path.open("rb") as fh:
        elf = ELFFile(fh)
        loads = [s for s in elf.iter_segments() if s["p_type"] == "PT_LOAD"]
        for s in elf.iter_sections():
            if not s["sh_flags"] & 2 or not s["sh_size"]:  # SHF_ALLOC
                continue
            run_at = at(s["sh_addr"])
            if run_at:
                run_at.used += s["sh_size"]
            if s["sh_type"] == "SHT_NOBITS":
                continue
            for seg in loads:  # initialised RAM also costs space where it is stored
                if seg["p_vaddr"] <= s["sh_addr"] < seg["p_vaddr"] + max(seg["p_memsz"], 1):
                    stored = at(seg["p_paddr"] + s["sh_addr"] - seg["p_vaddr"])
                    if stored and stored is not run_at:
                        stored.used += s["sh_size"]
                    break
        tab = elf.get_section_by_name(".symtab")
        for y in tab.iter_symbols() if tab else ():
            kind = y["st_info"]["type"]
            if y["st_shndx"] == "SHN_ABS" or not y["st_size"]:
                img.absolutes[y.name] = y["st_value"]
            if kind not in ("STT_FUNC", "STT_OBJECT") or not y["st_size"]:
                continue
            addr = y["st_value"] & ~1 if kind == "STT_FUNC" else y["st_value"]
            r = at(addr)
            img.syms[y.name] = Sym(y.name, addr, y["st_size"], kind == "STT_FUNC", r.name if r else "")
    out = run(["arm-none-eabi-nm", "-S", "-l", str(elf_path)], root).out
    for m in re.finditer(r"^[0-9a-f]+ [0-9a-f]+ \w (\S+)\t(.+):(\d+)$", out, re.M):
        if m[1] in img.syms:
            img.syms[m[1]].path, img.syms[m[1]].line = m[2], int(m[3])
    return img


# ---- stack depth -----------------------------------------------------------------------------

def stack_graph(work: Path) -> tuple[dict[str, int], dict[str, set[str]], set[str]]:
    """Read GCC's -fcallgraph-info=su output: frame sizes, calls, and functions with dynamic frames."""
    frames: dict[str, int] = {}
    calls: dict[str, set[str]] = defaultdict(set)
    dynamic: set[str] = set()
    for f in work.rglob("*.ci"):
        text = f.read_text("utf-8", "replace")
        for m in re.finditer(r'node: \{ title: "([^"]+)" label: "([^"]*)"', text):
            s = re.search(r"(\d+) bytes \((\S+?)\)", m[2])
            if s:
                name = m[1].split(":")[-1]
                frames[name] = max(frames.get(name, 0), int(s[1]))
                if "dynamic" in s[2] and "bounded" not in s[2]:
                    dynamic.add(name)
        for m in re.finditer(r'edge: \{ sourcename: "([^"]+)" targetname: "([^"]+)"', text):
            calls[m[1].split(":")[-1]].add(m[2].split(":")[-1])
    return frames, calls, dynamic


def deepest(root: str, frames: dict[str, int], calls: dict[str, set[str]]) -> tuple[int, list[str], set[str]]:
    """Worst-case depth from root, the path that reaches it, and any recursive functions met."""
    memo: dict[str, tuple[int, list[str]]] = {}
    recursive: set[str] = set()

    def walk(fn: str, active: tuple[str, ...]) -> tuple[int, list[str]]:
        if fn in active:
            recursive.add(fn)
            return 0, []
        if fn in memo:
            return memo[fn]
        best: tuple[int, list[str]] = (0, [])
        for c in sorted(calls.get(fn, ())):
            best = max(best, walk(c, (*active, fn)), key=lambda t: t[0])
        memo[fn] = (frames.get(fn, 0) + best[0], [fn, *best[1]])
        return memo[fn]

    depth, path = walk(root, ())
    return depth, path, recursive


# ---- placement advice ------------------------------------------------------------------------

def heat(sym: Sym, isr_reach: dict[str, int], profile: dict[str, float], cfg: dict) -> float:
    """How much a function gains from tightly coupled memory. Measured cycles beat every heuristic."""
    if profile:
        return profile.get(sym.name, 0.0)
    score = 0.0
    if ISR.search(sym.name):
        score += 10
    elif sym.name in isr_reach:
        score += 8 / isr_reach[sym.name]
    if any(re.search(p, sym.name) for p in cfg.get("hot_patterns", [])):
        score += 12
    if HOT.search(sym.name):
        score += 3
    if COLD.search(sym.name):
        score -= 8
    return score


def reach_from_isrs(calls: dict[str, set[str]], names) -> dict[str, int]:
    dist: dict[str, int] = {}
    todo = [(n, 0) for n in names if ISR.search(n)]
    while todo:
        n, d = todo.pop(0)
        for c in calls.get(n, ()):
            if c not in dist:
                dist[c] = d + 1
                todo.append((c, d + 1))
    return dist


def plan(img: Image, scores: dict[str, float], reach: dict[str, int], reserve: float, profiled: bool) -> list[dict]:
    """Greedy fit of hot functions into free ITCM, evicting cold ones first when that helps."""
    itcm = next((r for r in img.regions.values() if r.kind == "itcm"), None)
    if not itcm:
        return []
    moves: list[dict] = []
    free = int(itcm.length * (1 - reserve)) - itcm.used
    inside = sorted((s for s in img.syms.values() if s.func and s.region == itcm.name and scores[s.name] <= 0 and s.name not in reach),
                    key=lambda s: (scores[s.name], -s.size))
    outside = sorted((s for s in img.syms.values() if s.func and s.region != itcm.name and scores[s.name] >= 5),
                     key=lambda s: scores[s.name] / s.size, reverse=True)

    def evict(until: int) -> None:
        nonlocal free
        while free < until and inside:
            s = inside.pop(0)
            free += s.size
            moves.append({"symbol": s.name, "size": s.size, "from": itcm.name, "to": "flash", "why": "no cycles in the profile" if profiled else "not reached from an interrupt"})

    evict(0)
    for s in outside[:40]:
        if s.size > free and s.size <= free + sum(c.size for c in inside):
            evict(s.size)
        if s.size <= free:
            free -= s.size
            moves.append({"symbol": s.name, "size": s.size, "from": s.region, "to": itcm.name,
                          "why": "measured cycles" if profiled else "interrupt handler" if ISR.search(s.name)
                          else "called from an interrupt" if s.name in reach else "name suggests a hot routine"})
    return moves


def build_flags_shim(work: Path) -> dict:
    """Put a compiler wrapper first on PATH so any build system emits stack and debug data."""
    shim = work / ".review-shim"
    shim.mkdir(exist_ok=True)
    for cc in ("arm-none-eabi-gcc", "arm-none-eabi-g++"):
        real = shutil.which(cc)
        if real:
            (shim / cc).write_text(f'#!/bin/bash\nfor a in "$@"; do if [ "$a" = -c ]; then exec {real} "$@" -g -fcallgraph-info=su; fi; done\n'
                                   f'exec {real} "$@"\n')
            (shim / cc).chmod(0o755)
    env = {"PATH": f"{shim}:{os.environ['PATH']}"}
    if any(k.startswith("ZEPHYR_") for k in os.environ) or (work / "west.yml").is_file():
        # Zephyr calls its compiler by full path, and takes extra flags from here.
        env["EXTRA_CFLAGS"] = f"{os.environ.get('EXTRA_CFLAGS', '')} -g -fcallgraph-info=su".strip()
    return env


# ---- Zephyr's stacks: one for each thread, one for interrupts ---------------------------------

THREAD = re.compile(r"\bK_(?:KERNEL_)?THREAD_DEFINE\s*\(\s*(\w+)\s*,[^;]*?,\s*(\w+)\s*,|\bk_thread_create\s*\(\s*[^,;]+,\s*(\w+)\s*,\s*(?:\w+\s*\([^;()]*\)|[^,;()]+)\s*,\s*(?:\(\s*k_thread_entry_t\s*\)\s*)?&?(\w+)\s*,")
IRQ = re.compile(r"\bIRQ_(?:DIRECT_)?CONNECT\s*\(\s*(?:[^,;()]|\([^;()]*\))+,\s*(?:[^,;()]|\([^;()]*\))+,\s*(\w+)\s*[,)]")


def zephyr_stacks(img: Image) -> list[tuple[str, str, int, list[str]]]:
    """(what, stack symbol, size, functions that start on it), read from the sources that are in the image."""
    size = {n: s.size for n, s in img.syms.items() if not s.func}
    out = [("The main thread", "z_main_stack", size.get("z_main_stack", 0), ["bg_thread_main", "main"])]
    irqs = []
    for src in sorted({s.path for s in img.syms.values() if s.path}):
        try:
            text = Path(src).read_text("utf-8", "replace")
        except OSError:
            continue
        text = re.sub(r"/\*.*?\*/|//[^\n]*", "", text, flags=re.S)
        for m in THREAD.finditer(text):
            stack, entry = (f"_k_thread_stack_{m[1]}", m[2]) if m[1] else (m[3], m[4])
            if size.get(stack):
                out.append((f"Thread `{m[1] or entry}`", stack, size[stack], [entry]))
        irqs += [m[1] for m in IRQ.finditer(text)]
    out.append(("Interrupts", "z_interrupt_stacks", size.get("z_interrupt_stacks", 0), irqs))
    return out


def check_zephyr_stacks(ctx: Ctx, img: Image, old: Image | None, base: Path | None, frames: dict, calls: dict, extra: int) -> list[dict]:
    was = {}
    if old and base:
        f, c, _ = stack_graph(base)
        was = {sym: (max((deepest(e, f, c)[0] for e in entries), default=0), size) for _, sym, size, entries in zephyr_stacks(old)}
    rows = []
    for who, sym, size, entries in zephyr_stacks(img):
        depth, path, _ = max((deepest(e, frames, calls) for e in entries if e in frames), key=lambda t: t[0], default=(0, [], set()))
        if not size or not depth:
            continue
        need = depth + (0 if who == "Interrupts" else extra)
        rows.append({"name": who.replace("`", ""), "size": size, "worst": need, "path": path})
        if need <= size * 0.9 or (sym in was and was[sym][0] >= depth and was[sym][1] <= size):
            continue  # it fits, or this change did not make it worse
        big = max(path, key=lambda n: frames.get(n, 0))
        spot = next((img.syms[n] for n in sorted(path, key=lambda n: -frames.get(n, 0)) if n in img.syms and img.syms[n].path and ctx.rel(img.syms[n].path) in ctx.changed), None)
        ctx.add(Finding("tcm-fitment", "stack-overflow-risk", "embedded", "critical" if need > size else "high",
                        f"{who} may need {need:,} bytes of stack and has {size:,}. `{big}` alone takes {frames.get(big, 0):,}. Deepest path: {' → '.join(path[:8])}.",
                        ctx.rel(spot.path) if spot else "", spot.line if spot else 0, always=True,
                        fix="Move large local arrays to static storage, or make this stack bigger."))
    return rows


def analyse(ctx: Ctx, base: Path | None, build_log: str, built: bool) -> str | None:
    cfg = ctx.config.get("embedded", {})
    for m in re.finditer(r"region [`'\"](\S+?)['\"] overflowed by (\d+) bytes", build_log):
        ctx.add(Finding("tcm-fitment", "region-overflow", "embedded", "critical",
                        f"`{m[1]}` overflows by {int(m[2]):,} bytes, so the firmware does not link.", always=True,
                        fix="Move cold code or large buffers out of this region, or shrink them.", data={"region": m[1], "over": int(m[2])}))
    if not built:
        return "error: the firmware build failed"
    elf = ctx.root / cfg.get("elf", "")
    if not cfg.get("elf") or not elf.is_file():
        return f"error: ELF not found at {cfg.get('elf') or '(not set)'}"
    regions = find_regions(ctx.root, cfg)
    if not regions:
        return "error: no memory regions; set them in the project settings or point to the linker script"
    img = load(elf, regions, ctx.root)
    old = None
    if base and (base / cfg["elf"]).is_file():
        old = load(base / cfg["elf"], find_regions(base, cfg) or regions, base)

    warn, fail = float(cfg.get("warn_pct", 85)), float(cfg.get("fail_pct", 95))
    grow = int(cfg.get("max_growth_bytes", 4096))
    table = []
    for r in img.regions.values():
        before = old.regions[r.name].used if old and r.name in old.regions else None
        pct = 100 * r.used / r.length if r.length else 0
        delta = r.used - before if before is not None else None
        table.append({"name": r.name, "kind": r.kind, "size": r.length, "used": r.used, "pct": round(pct, 1), "base": before, "delta": delta})
        top = sorted(((s.size - (old.syms[n].size if old and n in old.syms and old.syms[n].region == s.region else 0), s)
                      for n, s in img.syms.items() if s.region == r.name), key=lambda t: -t[0])
        growers = [s for d, s in top if d > 0][:3] if old else []
        why = " Largest increases: " + ", ".join(f"`{s.name}` ({s.size:,} B)" for s in growers) + "." if growers else ""
        spot = next((s for s in growers if s.path and ctx.rel(s.path) in ctx.changed), None)
        where = {"path": ctx.rel(spot.path), "line": spot.line} if spot else {}
        if pct >= warn and (delta is None or delta > 0):
            ctx.add(Finding("tcm-fitment", "region-nearly-full", "embedded", "high" if pct >= fail else "medium",
                            f"`{r.name}` is {pct:.1f}% full ({r.used:,} of {r.length:,} bytes"
                            + (f", {delta:+,} in this change" if delta is not None else "") + f").{why}", always=True,
                            fix="See the placement plan in the review summary.", **where))
        elif delta is not None and r.kind in ("itcm", "dtcm") and delta > grow:
            ctx.add(Finding("tcm-fitment", "region-growth", "embedded", "medium",
                            f"This change adds {delta:,} bytes to `{r.name}` (limit {grow:,} per change).{why}", always=True, **where))

    frames, calls, dynamic = stack_graph(ctx.root)
    profile: dict[str, float] = {}
    if cfg.get("profile") and (ctx.root / cfg["profile"]).is_file():  # CSV: symbol,cycles
        for row in csv.reader((ctx.root / cfg["profile"]).read_text().splitlines()):
            if len(row) >= 2 and re.fullmatch(r"[\d.]+", row[1].strip()):
                profile[row[0].strip()] = float(row[1])
    reach = reach_from_isrs(calls, img.syms)
    scores = {n: heat(s, reach, profile, cfg) for n, s in img.syms.items()}
    moves = plan(img, scores, reach, float(cfg.get("reserve_pct", 10)) / 100, bool(profile))

    dtcm = {r.name for r in img.regions.values() if r.kind == "dtcm"}
    if not cfg.get("dma_reaches_dtcm", False):
        for s in img.syms.values():
            if not s.func and s.region in dtcm and DMA.search(s.name) and (not old or s.name not in old.syms or old.syms[s.name].region != s.region):
                ctx.add(Finding("tcm-fitment", "dma-buffer-in-dtcm", "embedded", "high",
                                f"`{s.name}` looks like a DMA buffer and is placed in `{s.region}`, which most DMA controllers cannot reach.",
                                ctx.rel(s.path) if s.path else "", s.line, always=True,
                                fix="Place it in a DMA-reachable RAM section and align it to the cache line, e.g. "
                                    "`__attribute__((section(\".dma_ram\"), aligned(32)))`."))

    stack = None
    if frames:
        main = cfg.get("entry", "main")
        depth, path, rec = deepest(main, frames, calls)
        isr = max((deepest(n, frames, calls) for n in frames if ISR.search(n)), key=lambda t: t[0], default=(0, [], set()))
        need = depth + isr[0] + (int(cfg.get("exception_frame", 104)) if isr[0] else 0)
        size = cfg.get("stack_size") or next((img.absolutes[n] for n in ("_Min_Stack_Size", "__stack_size__", "__STACK_SIZE", "_stack_size") if n in img.absolutes), None)
        size = num(str(size)) if size else None
        zephyr = "z_main_stack" in img.syms
        if zephyr:  # interrupts have a stack of their own there
            need, size = need - isr[0], img.syms["z_main_stack"].size
        stack = {"worst": need, "main": depth, "isr": isr[0], "path": path, "isr_path": isr[1], "size": size,
                 "uncounted": sorted({c for n in path + isr[1] for c in calls.get(n, ()) if c not in frames})[:10],
                 "unbounded": sorted(rec | isr[2] | (dynamic & set(path + isr[1])))}
        if zephyr:
            stack["threads"] = check_zephyr_stacks(ctx, img, old, base, frames, calls, int(cfg.get("exception_frame", 104)))
        elif size and need > size * 0.9:
            blind = stack["uncounted"]
            ctx.add(Finding("tcm-fitment", "stack-overflow-risk", "embedded", "critical" if need > size else "high",
                            f"Worst-case stack use is {need:,} bytes and {size:,} are reserved. Deepest path: {' → '.join(path[:8])}"
                            + (f", interrupted by {' → '.join(isr[1][:5])}" if isr[1] else "") + "."
                            + (f" Library calls with unknown frames are not counted: {', '.join(blind)}." if blind else ""), always=True,
                            fix="Move large local arrays to static storage or increase the stack."))
        for n in sorted(frames):  # also in threads and interrupts, which main does not call
            s = img.syms.get(n)
            if s and s.path and ctx.rel(s.path) in ctx.changed and n in deepest(n, frames, calls)[2]:
                ctx.add(Finding("tcm-fitment", "recursion", "embedded", "medium", f"`{n.split('.')[0]}` is recursive, so its stack use has no static limit.",
                                s.path, s.line, fix="Use a loop with a bounded work list."))
    ctx.metrics["memory"] = {"regions": table, "moves": moves[:20], "stack": stack, "profiled": bool(profile)}
    return None

"""A whole-program picture of C and C++ firmware: who can run when, what they touch, and which locks they hold.

Source is parsed, not compiled, so it works without a toolchain. Everything here prefers silence to a guess: a name that
cannot be resolved, a call through a pointer, or code whose context is unknown never leads to a finding.
"""
from __future__ import annotations

import ast
import re
import subprocess
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import tree_sitter as ts

from .common import Ctx

C_EXT = (".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".ino")
NOT_FIRMWARE = re.compile(r"(^|/)(tests?|unittests?|unit_tests?|mocks?|sim|simulator|sitl|host)(/|$)", re.I)
MAX_FILES, MAX_SECONDS = 6000, 240
NEAR_FILES = 700  # of a larger repository, read this many files around the change

# ---- names ------------------------------------------------------------------------------------

CORE_EXCEPTIONS = re.compile(r"^(Reset|HardFault|MemManage|BusFault|UsageFault|SecureFault|NMI|DebugMon|SVC|PendSV|Undef\w*|Abort|Prefetch\w*|DataAbort|DAbt|PAbt|SWI)_?(Handler|Interrupt)?$", re.I)
ISR_NAME = re.compile(r"(_IRQHandler|_IrqHandler|_irq_handler|_ISR|_isr|_vect|_FIQHandler|_fiq_handler)$|^HAL_\w+Callback$|^(IRQ|FIQ)_?(Interrupt|Handler)$|^SysTick_Handler$")
ISR_BARE = re.compile(r"^[A-Z][A-Za-z0-9]*(_[A-Za-z0-9]+)*_Handler$")  # void NAME(void) in a vector table
FIQ_NAME = re.compile(r"(^|_)FIQ|Fiq[A-Z_]|_fiq(_|$)")
REGISTER = re.compile(r"(irq|isr|intc?|interrupt|vector|vim|exti|gic|vic).*(connect|set|attach|register|request|install|handler|map|init|create)|"
                      r"(connect|set|attach|register|request|install|create)\w*(irq|isr|interrupt|vector|exti|gic|vic)", re.I)
CREATE = re.compile(r"^(xTaskCreate\w*|osThreadNew|k_thread_create|tx_thread_create|OSTaskCreate\w*|rt_thread_(create|init)|pthread_create)$")
DECLARED_TASK = re.compile(r"\b(?:K_THREAD_DEFINE\s*\(\s*\w+\s*,[^,]+,\s*(\w+)|osThreadDef\s*\(\s*\w+\s*,\s*(\w+))")
# Zephyr: who calls a function follows from the call or macro that it is handed to. Value: which arguments are functions.
ZEPHYR_ISR = {"IRQ_CONNECT": (2,), "IRQ_DIRECT_CONNECT": (2,), "irq_connect_dynamic": (2,), "arch_irq_connect_dynamic": (2,), "ISR_DIRECT_DECLARE": (0,), "z_arm_nmi_set_handler": (0,),
              "K_TIMER_DEFINE": (1, 2), "k_timer_init": (1, 2), "gpio_init_callback": (1,), "uart_irq_callback_set": (1,), "uart_irq_callback_user_data_set": (1,), "uart_callback_set": (1,)}
ZEPHYR_WORK = {"k_work_init": (1,), "k_work_init_delayable": (1,), "K_WORK_DEFINE": (1,), "K_WORK_DELAYABLE_DEFINE": (1,)}
ZEPHYR_CALL = re.compile(rf"\b({'|'.join([*ZEPHYR_ISR, *ZEPHYR_WORK])})\s*\(")
ZEPHYR_FIELD = re.compile(r"\bdma_callback\s*=\s*&?(\w+)|struct\s+counter_(?:alarm|top)_cfg\s+\w+\s*=\s*\{[^}]*?\.callback\s*=\s*&?(\w+)|\b(?:alarm|top)_cfg\.callback\s*=\s*&?(\w+)")
WORK_QUEUE = "the system work queue"
API_TABLE = re.compile(r"(?:DEVICE_API\s*\([^)]*\)|\bstruct\s+\w*(?:_api|_ops|_driver)\s+\w+)\s*=\s*\{(.*?)\n\s*\}", re.S)
DRIVER_DATA = re.compile(r"\bstruct\s+(\w+)\s*\*\s*(?:const\s+)?\w+\s*=\s*(?:\([^)]*\)\s*)?\w+->data\s*[;,]")
PRAGMA_ISR = re.compile(r"#\s*pragma\s+(?:INTERRUPT\s*\(\s*(\w+)\s*,\s*(IRQ|FIQ)|vector\s*=)", re.I)

LOCKS = {  # name -> (what it takes, True for take)
    "__disable_irq": ("irq", 1), "__enable_irq": ("irq", 0), "__disable_fiq": ("fiq", 1), "__enable_fiq": ("fiq", 0),
    "__disable_interrupt": ("irq", 1), "__enable_interrupt": ("irq", 0), "cli": ("irq", 1), "sei": ("irq", 0), "noInterrupts": ("irq", 1), "interrupts": ("irq", 0),
    "_disable_interrupt_": ("irq+fiq", 1), "_enable_interrupt_": ("irq+fiq", 0), "_disable_IRQ_interrupt_": ("irq", 1), "_enable_IRQ_interrupt_": ("irq", 0),
    "_disable_FIQ_interrupt_": ("fiq", 1), "_enable_FIQ_interrupt_": ("fiq", 0), "_disable_IRQ": ("irq", 1), "_enable_IRQ": ("irq", 0), "_disable_interrupts": ("irq+fiq", 1),
    "Xil_ExceptionDisable": ("irq", 1), "Xil_ExceptionEnable": ("irq", 0),
    "taskENTER_CRITICAL": ("crit", 1), "taskEXIT_CRITICAL": ("crit", 0), "portENTER_CRITICAL": ("crit", 1), "portEXIT_CRITICAL": ("crit", 0),
    "taskENTER_CRITICAL_FROM_ISR": ("crit", 1), "taskEXIT_CRITICAL_FROM_ISR": ("crit", 0), "taskDISABLE_INTERRUPTS": ("irq", 1), "taskENABLE_INTERRUPTS": ("irq", 0),
    "portDISABLE_INTERRUPTS": ("irq", 1), "portENABLE_INTERRUPTS": ("irq", 0), "portSET_INTERRUPT_MASK_FROM_ISR": ("irq", 1), "portCLEAR_INTERRUPT_MASK_FROM_ISR": ("irq", 0),
    "OS_ENTER_CRITICAL": ("crit", 1), "OS_EXIT_CRITICAL": ("crit", 0), "CPU_CRITICAL_ENTER": ("crit", 1), "CPU_CRITICAL_EXIT": ("crit", 0),
    "rt_hw_interrupt_disable": ("irq", 1), "rt_hw_interrupt_enable": ("irq", 0), "tx_interrupt_control": ("irq", 2),
    "irq_lock": ("crit", 1), "irq_unlock": ("crit", 0), "k_spin_lock": ("spin", 1), "k_spin_unlock": ("spin", 0),
    "spin_lock_irqsave": ("spin", 1), "spin_unlock_irqrestore": ("spin", 0), "vTaskSuspendAll": ("sched", 1), "xTaskResumeAll": ("sched", 0), "k_sched_lock": ("sched", 1), "k_sched_unlock": ("sched", 0),
    "NVIC_DisableIRQ": ("irq", 1), "NVIC_EnableIRQ": ("irq", 0), "HAL_NVIC_DisableIRQ": ("irq", 1), "HAL_NVIC_EnableIRQ": ("irq", 0),
    "GIC_DisableIRQ": ("irq", 1), "GIC_EnableIRQ": ("irq", 0), "IRQ_Disable": ("irq", 1), "IRQ_Enable": ("irq", 0), "XScuGic_Disable": ("irq", 1), "XScuGic_Enable": ("irq", 0),
    "vimDisableInterrupt": ("irq+fiq", 1), "vimEnableInterrupt": ("irq+fiq", 0),
    "__set_PRIMASK": ("irq", 2), "__set_BASEPRI": ("irq", 2), "__set_BASEPRI_MAX": ("irq", 1), "__set_FAULTMASK": ("irq", 2), "__set_CPSR": ("irq", 2),
    "xSemaphoreTake": ("mutex", 1), "xSemaphoreGive": ("mutex", 0), "xSemaphoreTakeRecursive": ("mutex", 1), "xSemaphoreGiveRecursive": ("mutex", 0),
    "osMutexAcquire": ("mutex", 1), "osMutexRelease": ("mutex", 0), "osMutexWait": ("mutex", 1), "osSemaphoreAcquire": ("mutex", 1), "osSemaphoreRelease": ("mutex", 0), "osSemaphoreWait": ("mutex", 1),
    "k_mutex_lock": ("mutex", 1), "k_mutex_unlock": ("mutex", 0), "k_sem_take": ("mutex", 1), "k_sem_give": ("mutex", 0), "tx_mutex_get": ("mutex", 1), "tx_mutex_put": ("mutex", 0),
    "OSMutexPend": ("mutex", 1), "OSMutexPost": ("mutex", 0), "pthread_mutex_lock": ("mutex", 1), "pthread_mutex_unlock": ("mutex", 0), "rt_mutex_take": ("mutex", 1), "rt_mutex_release": ("mutex", 0),
}
LOCK_WORDS = [  # for the wrappers that every project writes; only used when the wrapper's body does not tell
    (re.compile(r"(enter|begin|start)_?critical|critical_?(section_?)?(enter|begin|start)|(disable|mask|block|suspend)_?(all_?)?(irqs?|interrupts?)$|(irqs?|interrupts?)_?(disable|lock|save|mask)", re.I), 1),
    (re.compile(r"(exit|leave|end)_?critical|critical_?(section_?)?(exit|leave|end)|(enable|unmask|restore|unblock|resume)_?(all_?)?(irqs?|interrupts?)$|(irqs?|interrupts?)_?(enable|unlock|restore|unmask)", re.I), 0),
]
PERIPHERAL_OFF = re.compile(r"(DISABLE|Disable)_?(\w*_)?(IT|IRQ|Interrupt|INT)(_|$|[A-Z])")
PERIPHERAL_ON = re.compile(r"(ENABLE|Enable)_?(\w*_)?(IT|IRQ|Interrupt|INT)(_|$|[A-Z])")
IE_BITS = re.compile(r"IE\w{0,3}\b|_IE\b|IMR|INTEN|TIMSK|IRQ|_INT_")
SCOPED = {"ATOMIC_BLOCK": "irq", "ATOMIC_BLOCK_NB": "irq", "K_SPINLOCK": "spin", "CRITICAL_SECTION": "crit"}
IN_ISR = re.compile(r"in_?(side_?)?(isr|irq|interrupt|handler_?mode)\b|xPort\w*InsideInterrupt|InsideInterrupt|InInterrupt|__get_IPSR|k_is_in_isr", re.I)
GUARD = re.compile(r"\b(lock_guard|unique_lock|scoped_lock|\w*(Critical|Interrupt|Irq|IRQ)\w*(Lock|Guard|Section)\w*|\w*(Mutex|Lock)Guard\w*|ScopedLock)\b")
ATOMIC = re.compile(r"\b(_Atomic|atomic_\w+|std::atomic|atomic<|atomic_t|sig_atomic_t)")
BARRIER = re.compile(r"^(__DMB|__DSB|__dmb|__dsb|__ISB|dmb|dsb|_?mb|wmb|rmb|__sync_synchronize|__atomic_thread_fence|atomic_thread_fence|atomic_signal_fence|barrier|__COMPILER_BARRIER|compiler_barrier|_?dsb_?|_?dmb_?|data_sync_barrier|data_mem_barrier|portMEMORY_BARRIER|MEMORY_BARRIER)$")


# ---- what parsing gives ----------------------------------------------------------------------

@dataclass
class Var:
    name: str
    path: str
    line: int
    type: str
    text: str
    static: bool = False
    extern: bool = False
    const: bool = False
    volatile: bool = False
    atomic: bool = False
    pointer: bool = False
    dims: list[str] | None = None
    init: bool = False

    @property
    def key(self) -> str:
        return f"{self.path}:{self.name}" if self.static else self.name


@dataclass
class Arg:
    text: str
    base: str = ""  # the variable it names, after casts, & and [0]
    path: str = ""
    addr: bool = False
    lines: int = 0


@dataclass
class Func:
    name: str
    path: str
    line: int
    static: bool
    params: list[str]
    void: bool
    attr: str = ""
    types: dict[str, str] = field(default_factory=dict)  # of the parameters that are pointers
    end: int = 0
    body: list = field(default_factory=list)
    locals: dict[str, Var] = field(default_factory=dict)
    alias: dict[str, Arg] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.path}:{self.name}"


@dataclass
class FileModel:
    path: str
    funcs: list[Func] = field(default_factory=list)
    vars: list[Var] = field(default_factory=list)
    structs: dict[str, dict[str, Var]] = field(default_factory=dict)
    types: dict[str, str] = field(default_factory=dict)
    defines: dict[str, str] = field(default_factory=dict)
    top_calls: list[tuple[str, list[Arg]]] = field(default_factory=list)
    taken: set[str] = field(default_factory=set)
    tasks: set[str] = field(default_factory=set)
    isrs: dict[str, str] = field(default_factory=dict)
    work: set[str] = field(default_factory=set)  # run by the system work queue
    api: set[str] = field(default_factory=set)  # listed in a driver's table of functions
    driver_data: set[str] = field(default_factory=set)  # structs that `dev->data` points at
    zephyr: bool = False


# Body items: ("acc", name, path, mode, line, detail) ("call", name, args, line) ("if", test, then, other, its text, line)
#             ("loop", test, body, endless) ("end",) ("ret", line) ("init", local, line) ("scope", kind, body) ("asm", text, line)
#             ("mask", taken, line) ("point", register text, arg, line)

_parsers: dict[str, ts.Parser] = {}


def parser(path: str) -> ts.Parser:
    lang = "c" if path.endswith((".c", ".h")) else "cpp"
    if lang not in _parsers:
        mod = __import__(f"tree_sitter_{lang}")
        _parsers[lang] = ts.Parser(ts.Language(mod.language()))
    return _parsers[lang]


def text(n: ts.Node | None) -> str:
    return n.text.decode("utf-8", "replace") if n is not None else ""


def line(n: ts.Node) -> int:
    return n.start_point[0] + 1


def bare(n: ts.Node | None) -> ts.Node | None:
    """Without casts and parentheses."""
    while n is not None and n.type in ("parenthesized_expression", "cast_expression"):
        n = n.child_by_field_name("value") if n.type == "cast_expression" else next(iter(n.named_children), None)
    return n


def declared(d: ts.Node) -> tuple[str, bool, list[str], bool]:
    """Name, is it a pointer, array dimensions, is it a function prototype."""
    pointer, dims, proto = False, [], False
    while d is not None:
        if d.type in ("identifier", "field_identifier", "type_identifier", "qualified_identifier"):
            return text(d).split("::")[-1], pointer, dims, proto
        if d.type in ("pointer_declarator", "reference_declarator"):
            pointer, proto = True, False
        elif d.type == "array_declarator":
            dims.insert(0, text(d.child_by_field_name("size")))
            err = next((c for c in d.children if c.type == "ERROR"), None)
            if err is not None and err.named_children:  # MACRO uint8_t name[4]: the real name is in the error node
                return text(err.named_children[-1]), pointer, dims, proto
        elif d.type == "function_declarator":
            proto = True
        d = d.child_by_field_name("declarator") or next((c for c in d.named_children if c.type.endswith(("declarator", "identifier"))), None)
    return "", pointer, dims, proto


def variables(n: ts.Node, path: str) -> list[Var]:
    """The variables of one declaration."""
    full = text(n)
    after = n.next_named_sibling
    if n.parent is not None and after is not None and after.start_point[0] == n.end_point[0]:
        lead = next((c for c in after.children if c.type == "attribute_specifier"), None)  # split off by an unknown macro
        full += " " + text(lead) if lead is not None else ""
    kinds = [text(c) for c in n.children if c.type in ("storage_class_specifier", "type_qualifier")]
    typ = n.child_by_field_name("type")
    base = text(typ)
    if typ is not None and typ.type in ("struct_specifier", "union_specifier", "class_specifier"):
        base = text(typ.child_by_field_name("name")) or f"@{path}:{line(typ)}"
    out = []
    for d in n.children_by_field_name("declarator"):
        init = d.type == "init_declarator"
        inner = d.child_by_field_name("declarator") if init else d
        real = base
        if inner is not None and inner.type == "array_declarator" and inner.child_by_field_name("declarator") is not None and any(c.type == "ERROR" for c in inner.children):
            real = text(inner.child_by_field_name("declarator"))
        name, pointer, dims, proto = declared(inner)
        if not name or proto:
            continue
        head = full[: 400] if len(full) < 4000 else full[:400] + full[-100:]
        out.append(Var(name, path, line(d), real, head, "static" in kinds, "extern" in kinds, "const" in kinds and not pointer or bool(re.search(r"\*\s*const\b", head)),
                       "volatile" in kinds or bool(re.search(r"\bvolatile\b|\b__IO\b", full.split("=")[0])), bool(ATOMIC.search(full.split("=")[0])), pointer, dims or None, init))
    return out


class Reader:
    """Turns one function body into the small tree that `Program` walks."""

    def __init__(self, path: str, f: Func, out: FileModel):
        self.path, self.f, self.out = path, f, out

    def place(self, n: ts.Node | None) -> tuple[str, str] | None:
        """The variable and the field path an expression names, such as ('g_ring', '.head') or ('p', '->[3]')."""
        n = bare(n)
        if n is None:
            return None
        if n.type == "identifier":
            return text(n), ""
        if n.type == "field_expression":
            at = self.place(n.child_by_field_name("argument"))
            op = "->" if "->" in {c.type for c in n.children} else "."
            return (at[0], at[1] + op + text(n.child_by_field_name("field"))) if at else None
        if n.type == "subscript_expression":
            at = self.place(n.child_by_field_name("argument"))
            idx = n.child_by_field_name("index") or next((c for c in n.named_children if c.type == "subscript_argument_list"), None)
            i = text(idx).strip("[] ")
            return (at[0], f"{at[1]}[{i if re.fullmatch(r'[A-Z0-9_]+', i) else '?'}]") if at else None
        if n.type == "pointer_expression" and text(n).startswith("*"):
            at = self.place(n.child_by_field_name("argument"))
            return (at[0], at[1] + "->*") if at else None
        return None

    def arg(self, n: ts.Node) -> Arg:
        a = Arg(" ".join(text(n).split())[:120])
        b = bare(n)
        if b is not None and b.type == "pointer_expression" and text(b).startswith("&"):
            at = self.place(b.child_by_field_name("argument"))
            if at:
                a.base, a.path, a.addr = at[0], re.sub(r"\[(0|\?)\]$", "", at[1]), True
        elif b is not None:
            if b.type == "binary_expression":  # buf + offset
                b = bare(b.child_by_field_name("left"))
            at = self.place(b)
            if at:
                a.base, a.path = at
        return a

    def touch(self, items: list, n: ts.Node, mode: str, detail: str = "") -> None:
        at = self.place(n)
        if at is None:
            for c in n.named_children:
                self.expr(items, c)
            return
        items.append(("acc", at[0], at[1], mode, line(n), detail))
        for c in self.indexes(n):
            self.expr(items, c)

    def indexes(self, n: ts.Node | None):
        while (n := bare(n)) is not None and n.type in ("field_expression", "subscript_expression", "pointer_expression"):
            if n.type == "subscript_expression":
                idx = n.child_by_field_name("index") or next((c for c in n.named_children if c.type == "subscript_argument_list"), None)
                if idx is not None:
                    yield idx
            n = n.child_by_field_name("argument")

    def expr(self, items: list, n: ts.Node | None) -> None:
        if n is None:
            return
        t = n.type
        if t in ("identifier", "field_expression", "subscript_expression"):
            self.touch(items, n, "r")
        elif t == "assignment_expression":
            left, right, op = n.child_by_field_name("left"), n.child_by_field_name("right"), text(n.child_by_field_name("operator"))
            self.expr(items, right)
            shown, value = " ".join(text(left).split()), bare(right)
            if op in ("&=", "|=") and IE_BITS.search(text(right)) and ("->" in shown or shown.isupper()):
                items.append(("mask", op == "&=", line(n)))
            if re.search(r"(->|\.)(M0AR|M1AR|CMAR|CM0AR|MAR|CDAR|SADDR|DADDR|SAR|DAR|NDTR|source_address|dest_address)$", shown) or re.search(r"desc\w*.*(addr|buf|ptr)\w*$", shown, re.I):
                items.append(("point", shown, self.arg(right), line(n)))
            if shown == "SREG":
                items.append(("mask", False, line(n)))
            at = self.place(left)
            again = at is not None and any(i[0] == "acc" and i[1:3] == at and i[3] == "r" for i in self.reads(right))
            constant = value is not None and (value.type in ("number_literal", "true", "false", "null", "char_literal") or bool(re.fullmatch(r"[A-Z][A-Z0-9_]*", text(value))))
            self.touch(items, left, "rmw" if op != "=" or again else "w", "const" if constant and op == "=" else "")
        elif t == "update_expression":
            self.touch(items, n.child_by_field_name("argument"), "rmw")
        elif t == "pointer_expression":
            if text(n).startswith("&"):
                items.append(("addr", self.arg(n), line(n)))
                for c in self.indexes(n.child_by_field_name("argument")):
                    self.expr(items, c)
            else:
                self.touch(items, n, "r")
        elif t == "call_expression":
            self.call(items, n)
        elif t in ("sizeof_expression", "alignof_expression", "type_descriptor"):
            return
        elif t == "gnu_asm_expression":
            for c in n.named_children:
                self.expr(items, c)
            items.append(("asm", text(n), line(n)))
        elif t == "lambda_expression":
            return
        else:
            for c in n.named_children:
                self.expr(items, c)

    def reads(self, n: ts.Node | None) -> list:
        items: list = []
        self.expr(items, n)
        return items

    def call(self, items: list, n: ts.Node) -> None:
        fn = n.child_by_field_name("function")
        args = [a for a in n.child_by_field_name("arguments").named_children if a.type != "comment"]
        if fn.type != "identifier" and fn.type != "qualified_identifier":
            self.expr(items, fn)
        name = text(fn).split("::")[-1] if fn.type in ("identifier", "qualified_identifier") else ""
        parsed = [self.arg(a) for a in args]
        for a, p in zip(args, parsed, strict=True):
            if not p.addr or bare(a).type != "pointer_expression":
                self.expr(items, a)
        items.append(("call", name, parsed, line(n)))

    def block(self, nodes) -> list:
        items: list = []
        for n in nodes:
            self.stmt(items, n)
        return items

    def stmt(self, items: list, n: ts.Node | None) -> None:
        if n is None:
            return
        t = n.type
        if t in ("comment", "break_statement", "continue_statement", "goto_statement"):
            if t != "comment":
                items.append(("end",))
        elif t == "return_statement":
            for c in n.named_children:
                self.expr(items, c)
            items.append(("ret", line(n)))
        elif t == "compound_statement":
            kids = n.named_children
            guard = next((i for i, c in enumerate(kids) if c.type == "declaration" and GUARD.search(text(c.child_by_field_name("type")))), None)
            if guard is None:
                items += self.block(kids)
            else:
                m = re.search(r"\(([^)]*)\)|\{([^}]*)\}", text(kids[guard]))
                kind = "irq" if re.search("irq|interrupt|critical", text(kids[guard]), re.I) else "mutex:" + (m[1] or m[2] or "" if m else "")
                items += self.block(kids[:guard]) + [("scope", kind, self.block(kids[guard + 1:]))]
        elif t == "if_statement":
            other = n.child_by_field_name("alternative")
            test = self.reads(n.child_by_field_name("condition"))
            if IN_ISR.search(cond := text(n.child_by_field_name("condition"))):
                test.append(("isr?", -1 if re.match(r"\(\s*!|.*==\s*0", cond, re.S) else 1))
            items.append(("if", test, self.one(n.child_by_field_name("consequence")), self.block(other.named_children) if other is not None else [], cond, line(n)))
        elif t in ("while_statement", "do_statement", "for_statement", "for_range_loop"):
            cond = n.child_by_field_name("condition")
            if t == "for_statement":
                start = n.child_by_field_name("initializer")
                self.stmt(items, start) if start is not None and start.type == "declaration" else self.expr(items, start)
            shown = re.sub(r"[()\s]", "", text(cond))
            endless = shown in ("1", "true", "TRUE") or (t == "for_statement" and cond is None)
            body = self.one(n.child_by_field_name("body"))
            if t == "for_statement":
                body = body + self.reads(n.child_by_field_name("update"))
            items.append(("loop", self.reads(cond), body, endless, line(n)))
        elif t == "switch_statement":
            self.expr(items, n.child_by_field_name("condition"))
            for case in n.child_by_field_name("body").named_children:
                items.append(("if", [], self.block(case.named_children) if case.type == "case_statement" else self.one(case), []))
        elif t == "declaration":
            self.local(items, n)
        elif t == "function_definition":  # ATOMIC_BLOCK(...) { } looks like one
            name = text(n.child_by_field_name("type"))
            items.append(("scope", SCOPED.get(name, ""), self.one(n.child_by_field_name("body"))))
        elif t == "expression_statement":
            for c in n.named_children:
                self.expr(items, c)
        elif t.startswith("preproc") or t in ("labeled_statement", "case_statement", "else_clause", "ERROR", "linkage_specification"):
            items += self.block(c for c in n.named_children if not c.type.endswith("identifier"))
        elif t.endswith("_expression"):
            self.expr(items, n)
        elif t == "try_statement":
            items += self.block(n.named_children)

    def one(self, n: ts.Node | None) -> list:
        items: list = []
        self.stmt(items, n)
        return items

    def local(self, items: list, n: ts.Node) -> None:
        for v in variables(n, self.path):
            if v.static:
                v.name = f"{self.f.name}::{v.name}"
                self.out.vars.append(v)
                self.f.alias[v.name.split("::")[1]] = Arg("", v.name, "", False)
            else:
                self.f.locals[v.name] = v
        for d in n.children_by_field_name("declarator"):
            if d.type == "init_declarator":
                value = d.child_by_field_name("value")
                name, pointer, _, _ = declared(d.child_by_field_name("declarator"))
                self.expr(items, value)
                items.append(("init", name, line(d)))
                if pointer and "static" not in text(n)[:8]:
                    a = self.arg(value)
                    if a.base and a.base != name:
                        self.f.alias[name] = a


def read_file(root: Path, path: str) -> FileModel:
    data = (root / path).read_bytes()
    out = FileModel(path)
    source = data.decode("utf-8", "replace")
    for m in re.finditer(r"^[ \t]*#[ \t]*define[ \t]+(\w+)[ \t]+(.+?)[ \t]*(?://.*|/\*.*)?$", source, re.M):
        out.defines[m[1]] = m[2]
    for m in DECLARED_TASK.finditer(source):
        out.tasks.add(m[1] or m[2])
    out.zephyr = "<zephyr/" in source
    if out.zephyr:
        zephyr_names(source, out)
    lines = source.split("\n")
    for m in PRAGMA_ISR.finditer(source):
        if m[1]:
            out.isrs[m[1]] = m[2].upper()
        else:  # IAR: the function follows the pragma
            nxt = re.search(r"(\w+)\s*\(\s*void\s*\)", "\n".join(lines[source.count("\n", 0, m.start()) + 1:][:4]))
            if nxt:
                out.isrs[nxt[1]] = "IRQ"
    top = Reader(path, Func("", path, 0, False, [], True), out)
    stack = [parser(path).parse(data).root_node]
    while stack:
        n = stack.pop()
        t = n.type
        if t == "function_definition":
            f = function(n, path)
            if f:
                r = Reader(path, f, out)
                f.body = r.one(n.child_by_field_name("body"))
                for it in flat(f.body):  # a pointer that moves on is not an alias
                    if it[0] == "acc" and it[2] == "" and it[3] != "r" and f.alias.get(it[1]) is not None and f.alias[it[1]].text:
                        del f.alias[it[1]]
                out.funcs.append(f)
            continue
        if t == "declaration":
            if n.child_by_field_name("type") is not None:
                struct(n.child_by_field_name("type"), path, out)
            out.vars += variables(n, path)
            for d in n.children_by_field_name("declarator"):
                if d.type == "init_declarator":
                    names(d.child_by_field_name("value"), out.taken)
            continue
        if t == "type_definition":
            typ = n.child_by_field_name("type")
            struct(typ, path, out)
            for d in n.children_by_field_name("declarator"):
                name, pointer, dims, proto = declared(d)
                if name and not pointer and not proto and not dims:
                    out.types[name] = (text(typ.child_by_field_name("name")) or f"@{path}:{line(typ)}") if typ.type in ("struct_specifier", "union_specifier") else text(typ)
            continue
        if t in ("struct_specifier", "union_specifier", "class_specifier"):
            struct(n, path, out)
            if t != "class_specifier":
                continue
        if t == "expression_statement" and n.named_children and n.named_children[0].type == "call_expression":
            c = n.named_children[0]
            out.top_calls.append((text(c.child_by_field_name("function")), [top.arg(a) for a in c.child_by_field_name("arguments").named_children]))
            continue
        stack += reversed(n.named_children)
    return out


def arguments(source: str, start: int) -> list[str]:
    """The arguments of a call whose opening bracket is just before `start`, also inside a macro."""
    out, depth, at = [], 0, start
    for i in range(start, min(start + 1500, len(source))):
        c = source[i]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            if not depth:
                return [*out, source[at:i].strip()]
            depth -= 1
        elif c == "," and not depth:
            out.append(source[at:i].strip())
            at = i + 1
    return []


def zephyr_names(source: str, out: FileModel) -> None:
    flat_source = re.sub(r"\\\n", " ", source)
    for m in ZEPHYR_CALL.finditer(flat_source):
        args = arguments(flat_source, m.end())
        for n in ZEPHYR_ISR.get(m[1]) or ZEPHYR_WORK[m[1]]:
            name = args[n].lstrip("&") if n < len(args) else ""
            if re.fullmatch(r"[a-zA-Z_]\w*", name) and name != "NULL":
                if m[1] in ZEPHYR_ISR:
                    out.isrs[name] = "IRQ"
                else:
                    out.work.add(name)
    for m in ZEPHYR_FIELD.finditer(flat_source):
        out.isrs[m[1] or m[2] or m[3]] = "IRQ"
    for m in API_TABLE.finditer(source):
        out.api |= set(re.findall(r"\.\w+\s*=\s*&?(\w+)", m[1]))
    out.driver_data = set(DRIVER_DATA.findall(source))


def names(n: ts.Node, into: set[str]) -> None:
    todo = [n]
    while todo:
        x = todo.pop()
        if x.type == "identifier":
            into.add(text(x))
        todo += x.named_children


def function(n: ts.Node, path: str) -> Func | None:
    d, head = n.child_by_field_name("declarator"), text(n).split("{", 1)[0]
    if d is None:
        return None
    if d.type == "parenthesized_declarator":  # ISR(TIMER1_COMPA_vect) { }
        name = text(d).strip("() ").split(",")[0]
        return Func(name, path, line(n), False, [], True, "IRQ") if text(n.child_by_field_name("type")) in ("ISR", "SIGNAL") else None
    while d is not None and d.type != "function_declarator":
        d = d.child_by_field_name("declarator")
    if d is None:
        return None
    name = text(d.child_by_field_name("declarator")).split("::")[-1]
    ps = [p for p in d.child_by_field_name("parameters").named_children if p.type in ("parameter_declaration", "optional_parameter_declaration")]
    params = [declared(p.child_by_field_name("declarator"))[0] if p.child_by_field_name("declarator") is not None else "" for p in ps]
    void = text(n.child_by_field_name("type")).strip() == "void" and (not ps or (len(ps) == 1 and text(ps[0]) == "void"))
    m = re.search(r"interrupt\s*(?:\(\s*\"?(\w+)\"?\s*\))?\s*\)\s*\)|\b(__irq|__fiq|__interrupt|_interrupt|IRAM_ATTR)\b", head)
    attr = ("FIQ" if "FIQ" in (m[1] or m[2] or "").upper() else "" if m[2] == "IRAM_ATTR" else "IRQ") if m else ""
    if m and (m[1] or "").upper() in ("SWI", "ABORT", "UNDEF"):
        attr = ""
    types = {}
    for p, pn in zip(ps, params, strict=True):
        if pn and declared(p.child_by_field_name("declarator"))[1]:
            typ = p.child_by_field_name("type")
            types[pn] = text(typ.child_by_field_name("name")) if typ is not None and typ.type == "struct_specifier" else text(typ)
    return Func(name, path, line(n), bool(re.match(r"(.*\s)?static\b", head, re.S)), [] if params == [""] else params, void, attr, types, n.end_point[0] + 1)


def struct(n: ts.Node | None, path: str, out: FileModel) -> None:
    if n is None or n.type not in ("struct_specifier", "union_specifier") or n.child_by_field_name("body") is None:
        return
    name = text(n.child_by_field_name("name")) or f"@{path}:{line(n)}"
    fields: dict[str, Var] = {}
    todo = list(n.child_by_field_name("body").named_children)
    while todo:
        f = todo.pop(0)
        if f.type.startswith("preproc"):
            todo += f.named_children
        if f.type != "field_declaration":
            continue
        struct(f.child_by_field_name("type"), path, out)
        for v in variables(f, path):
            fields[v.name] = v
    out.structs[name] = fields


# ---- the linked program ----------------------------------------------------------------------

@dataclass(frozen=True)
class Access:
    var: str
    path: str
    mode: str
    line: int
    file: str
    func: str
    locks: frozenset
    detail: str = ""
    polled: bool = False
    call: tuple[str, int] | None = None  # the call that passed the variable in


class Program:
    def __init__(self, ctx: Ctx):
        cfg = ctx.config.get("firmware", {})
        self.cfg = cfg
        self.root = ctx.root
        self.changed = set(ctx.changed)
        self.files: list[FileModel] = []
        self.partial = False
        self.locks = dict(LOCKS)
        for pair in cfg.get("lock_functions", []):
            take, _, give = pair.replace(",", " ").strip().partition(" ")
            self.locks[take] = ("crit", 1)
            if give.strip():
                self.locks[give.strip()] = ("crit", 0)
        paths = sorted((str(p.relative_to(ctx.root)) for p in ctx.root.rglob("*") if p.suffix.lower() in C_EXT and p.is_file() and not p.is_symlink() and ".git" not in p.parts),
                       key=lambda p: (p not in ctx.changed, p))
        paths = [p for p in paths if (ctx.root / p).stat().st_size < (400_000 if p.endswith(".h") else 1_500_000) and (p in ctx.changed or not NOT_FIRMWARE.search(p))]
        self.near = len(paths) > MAX_FILES
        if self.near:
            paths = around(ctx, paths)
        end = time.time() + MAX_SECONDS
        for i, p in enumerate(paths):
            if i >= MAX_FILES or time.time() > end:
                self.partial = True
                break
            self.files.append(read_file(ctx.root, p))
        self.link()

    def note(self) -> str | None:
        if self.partial:
            return f"ok: read only {len(self.files)} source files, so something in the rest may be missed"
        return f"ok: large repository, so the {len(self.files)} source files closest to the change were read" if self.near else None

    # -- names to things
    def link(self) -> None:
        self.funcs: dict[str, Func] = {}
        self.by_name: dict[str, list[Func]] = defaultdict(list)
        self.vars: dict[str, Var] = {}
        self.structs: dict[str, dict[str, Var]] = {}
        self.types: dict[str, str] = {}
        self.defines: dict[str, str] = {}
        clash: set[str] = set()
        where: dict[str, set[str]] = defaultdict(set)
        for m in self.files:
            for v in m.vars:
                if not v.static and not v.extern:
                    where[v.name].add(v.path)
        for m in self.files:
            for v in m.vars:  # separate programs in one repository may each have a `state`
                if len(where[v.name]) > 1 and not v.extern and v.path.endswith((".c", ".cc", ".cpp", ".cxx")):
                    v.static = True
        self.driver_data = {t for m in self.files for t in m.driver_data}
        for m in self.files:
            for f in m.funcs:
                self.funcs.setdefault(f.key, f)
                self.by_name[f.name].append(f)
            for v in m.vars:
                old = self.vars.get(v.key)
                if old is None or (old.extern and not v.extern):
                    if old is not None:
                        v.volatile |= old.volatile
                    self.vars[v.key] = v
                elif v.extern:
                    old.volatile |= v.volatile
            for k, s in m.structs.items():
                if k in self.structs and {(n, x.type) for n, x in s.items()} != {(n, x.type) for n, x in self.structs[k].items()}:
                    clash.add(k)
                self.structs[k] = s
            self.types |= m.types
            for k, v in m.defines.items():
                if self.defines.setdefault(k, v) != v:
                    clash.add("#" + k)
        for k in clash:  # defined differently per target: not something to reason from
            self.structs.pop(k, None)
            if k[0] == "#":
                self.defines.pop(k[1:], None)
        for t in self.driver_data:
            if t in self.structs and self.structs[t]:
                at = next(iter(self.structs[t].values()))
                self.vars[f"@{t}"] = Var(t, at.path, at.line, t, "")
        self.effect: dict[str, tuple[frozenset, frozenset]] = {}
        for _ in range(3):
            new = {k: self.net(f) for k, f in self.funcs.items()}
            if new == self.effect:
                break
            self.effect = new
        self.roots()

    def callee(self, f: Func, name: str) -> Func | None:
        found = self.by_name.get(name, ())
        same = [g for g in found if g.path == f.path]
        if same:
            return same[0]
        found = [g for g in found if not g.static or g.path.endswith((".h", ".hpp"))]
        if len(found) > 1:
            here = f.path.rsplit("/", 1)[0]
            found = [g for g in found if g.path.rsplit("/", 1)[0] == here] or [g for g in found if g.body]
        return found[0] if len(found) == 1 else None

    def var(self, f: Func, name: str) -> Var | None:
        return self.vars.get(f"{f.path}:{name}") or self.vars.get(name)

    def where(self, f: Func, name: str, path: str) -> tuple[str, str, str]:
        """('global' | 'param' | 'local' | '', key, path), looking through simple local pointers."""
        for _ in range(3):
            t = f.types.get(name) or (f.locals[name].type if name in f.locals and f.locals[name].pointer else "")
            if path.startswith("->") and t in self.driver_data and f"@{t}" in self.vars:  # the state of a Zephyr device
                return "global", f"@{t}", "." + path[2:]
            a = f.alias.get(name)
            if a is None:
                break
            path = join(a, path)
            if a.base == name:
                break
            name = a.base
        if name in f.params:
            return "param", name, path
        if name in f.locals:
            return "local", name, path
        v = self.var(f, name)
        return ("global", v.key, path) if v else ("", name, path)

    # -- locks
    def lock_step(self, f: Func, item: tuple, held: frozenset) -> tuple[frozenset, frozenset, frozenset] | None:
        """(held after, taken, given) if this item changes what is held."""
        take: set[str] = set()
        give: set[str] = set()
        if item[0] == "asm":
            for m in re.finditer(r"cps(id|ie)\s*,?\s*([aif]+)", item[1], re.I):
                kinds = {{"i": "irq", "f": "fiq"}[c] for c in m[2].lower() if c in "if"}
                (take if m[1].lower() == "id" else give).update(kinds)
            if re.search(r"msr\s+(cpsr|primask|basepri)", item[1], re.I):
                (give if held & {"irq", "fiq"} else take).add("irq")
        elif item[0] == "mask":
            (take if item[1] else give).add("irq")
        elif item[0] == "call" and item[1]:
            name, args = item[1], item[2]
            known = self.locks.get(name)
            if known:
                kinds, act = {k if k not in ("mutex", "spin") else f"{k}:{args[0].text if args else ''}" for k in known[0].split("+")}, known[1]
                if act == 2:  # __set_PRIMASK(x): 1 masks, 0 or a saved value restores
                    value = args[0].text if args else ""
                    act = 1 if value in ("1", "TX_INT_DISABLE") else 0 if value == "0" or held & kinds else 1
                (take if act else give).update(kinds)
            else:
                g = self.callee(f, name)
                got = self.effect.get(g.key) if g else None
                if got and (got[0] or got[1]):
                    take |= got[0]
                    give |= got[1]
                elif PERIPHERAL_OFF.search(name):
                    take.add("irq")
                elif PERIPHERAL_ON.search(name):
                    give.add("irq")
                else:
                    for pattern, act in LOCK_WORDS:
                        if pattern.search(name):
                            (take if act else give).add("crit")
                            break
        if not take and not give:
            return None
        return (held - give) | take, frozenset(take), frozenset(give)

    def walk(self, f: Func, items: list, held: frozenset, seen, polled: bool = False) -> frozenset | None:
        """Visit every item with the locks held there. None means control does not fall out of the end."""
        for it in items:
            kind = it[0]
            if kind == "if":
                after = self.walk(f, it[1], held, seen, polled)
                held = held if after is None else after
                inside = in_isr(it[1])  # if (in_interrupt()) ...: that branch never runs in a task
                a = self.walk(f, it[2], held | {"isr"} if inside == 1 else held, seen, polled)
                b = self.walk(f, it[3], held | {"isr"} if inside == -1 else held, seen, polled)
                a, b = a and a - {"isr"} if inside == 1 else a, b and b - {"isr"} if inside == -1 else b
                if a is None and b is None and it[2] and it[3]:
                    return None
                held = b if a is None else a if b is None else a & b
                held = held if held is not None else frozenset()
            elif kind == "loop":
                quiet = not any(calls_out(x) for x in (it[1], it[2]))
                after = self.walk(f, it[1], held, seen, quiet)
                held = held if after is None else after
                after = self.walk(f, it[2], held, seen, polled)
                held = held if after is None else held & after
            elif kind == "scope":
                self.walk(f, it[2], held | {it[1]} if it[1] else held, seen, polled)
            elif kind in ("end", "ret"):
                seen(it, held, polled)
                return None
            else:
                seen(it, held, polled)
                step = self.lock_step(f, it, held)
                if step:
                    held = step[0]
        return held

    def net(self, f: Func) -> tuple[frozenset, frozenset]:
        """What a call to this function takes and gives, seen from outside."""
        given: set[str] = set()
        exits: list[frozenset] = []

        def seen(it, held, _):
            if it[0] == "ret":
                exits.append(held)
            step = self.lock_step(f, it, held)
            if step:
                given.update(step[2] - held)
        last = self.walk(f, f.body, frozenset(), seen)
        if last is not None:
            exits.append(last)
        return (frozenset.intersection(*exits) if exits else frozenset()), frozenset(given)

    # -- contexts
    def roots(self) -> None:
        patterns = [re.compile(p) for p in self.cfg.get("interrupt_handlers", [])]
        task_patterns = [re.compile(p) for p in self.cfg.get("task_functions", [])]
        self.isr: dict[str, str] = {}  # function key -> IRQ or FIQ
        self.task: dict[str, str] = {}  # function key -> name, for entries that an RTOS can preempt
        self.plain: set[str] = set()  # main and other thread code that does not preempt itself
        self.started: dict[str, set[str]] = defaultdict(set)
        self.calls: dict[str, list[tuple[str, int, frozenset, list[Arg]]]] = defaultdict(list)
        taken: set[str] = set()
        called: set[str] = set()
        own = {m.path: {f.name for f in m.funcs} for m in self.files}
        named = {n: k for m in self.files for n, k in m.isrs.items() if n not in own[m.path]}
        named_here = {(m.path, n): k for m in self.files for n, k in m.isrs.items()}
        work = {(m.path, n) for m in self.files for n in m.work}
        api = {(m.path, n) for m in self.files for n in m.api}
        zephyr = {m.path for m in self.files if m.zephyr}
        tasks = {n for m in self.files for n in m.tasks}

        def hand_over(f: Func | None, name: str, args: list[Arg]) -> None:
            entries = [g for a in args if a.base and not a.path and (not f or a.base not in f.locals) for g in [self.callee(f, a.base) if f else next(iter(self.by_name.get(a.base, ())), None)] if g]
            for g in entries:
                taken.add(g.key)
                if CREATE.match(name):
                    self.task[g.key] = g.name
                    if f:
                        self.started[f.key].add(g.key)
                elif name and REGISTER.search(name):
                    self.isr[g.key] = "FIQ" if FIQ_NAME.search(name) or any("FIQ" in a.text for a in args) else "IRQ"

        for m in self.files:
            for name, args in m.top_calls:
                hand_over(None, name, args)
            for n in m.taken:
                taken |= {g.key for g in self.by_name.get(n, ())}
        for f in self.funcs.values():
            def seen(it, held, _, f=f):
                if it[0] == "call":
                    g = self.callee(f, it[1]) if it[1] else None
                    if g:
                        called.add(g.key)
                        self.calls[f.key].append((g.key, it[3], held, it[2]))
                    hand_over(f, it[1], it[2])
                elif it[0] == "acc" and it[3] == "r" and not it[2] and it[1] not in f.locals and it[1] in self.by_name:
                    taken.update(g.key for g in self.by_name[it[1]])
            self.walk(f, f.body, frozenset(), seen)
        for f in self.funcs.values():
            here = named_here.get((f.path, f.name)) or (named.get(f.name) if not f.static else None)
            if here or f.attr or any(p.search(f.name) for p in patterns) or (not CORE_EXCEPTIONS.match(f.name) and (ISR_NAME.search(f.name) or (f.void and ISR_BARE.match(f.name)))):
                self.isr[f.key] = "FIQ" if "FIQ" in (here, f.attr) or FIQ_NAME.search(f.name) else "IRQ"
            elif f.name in tasks:
                self.task[f.key] = f.name
            elif (f.path, f.name) in work:
                self.task[f.key] = WORK_QUEUE
            elif f.name == "main" and f.path in zephyr:
                self.task[f.key] = "main"
            elif (f.path, f.name) in api or (f.name.startswith("cmd_") and "shell" in f.types.values()) or any(p.search(f.name) for p in task_patterns) or f.name in ("main", "loop") or (f.key in taken and re.search(r"(task|thread)(_?(main|func|entry|loop|fn))?$", f.name, re.I)):
                self.plain.add(f.key)
        self.task = {k: v for k, v in self.task.items() if k not in self.isr}
        self.plain -= set(self.task) | set(self.isr)
        if not self.plain and not self.task:  # a library: its entry points are what nobody here calls
            self.plain = {f.key for f in self.funcs.values() if f.key not in called | taken | set(self.isr) and not CORE_EXCEPTIONS.match(f.name)}
        elif self.near:  # callers may be outside of what was read: public functions of the change are entry points
            known = set(self.reach(set(self.isr) | set(self.task) | self.plain))
            quick = set(self.reach(set(self.isr)))
            by: dict[str, set[str]] = defaultdict(set)  # name -> who calls it, also where several files define it
            for f in self.funcs.values():
                for it in flat(f.body):
                    if it[0] == "call":
                        by[it[1]].add(f.key)
            known |= {f.key for f in self.funcs.values() if by[f.name] and by[f.name] <= quick}
            self.plain |= {f.key for f in self.funcs.values() if f.path in self.changed and not f.static and f.key not in known | taken and not CORE_EXCEPTIONS.match(f.name)}

    def reach(self, start: set[str], startup: bool = False) -> dict[str, frozenset]:
        """Functions reachable from `start`, with the locks held on every way in."""
        entry = {k: frozenset() for k in start}
        todo = list(start)
        while todo:
            k = todo.pop()
            f = self.funcs[k]
            skip = self.before_loop(f) if startup else 0
            for g, ln, held, _ in self.calls[k]:
                stays = next((True for i in flat_loops(self.funcs[g].body) if i[3]), False)  # main ends in a function that never returns
                if ln < skip and not stays or (startup and STARTUP.search(self.funcs[g].name)):
                    continue
                now = entry[k] | held
                new = now if g not in entry else entry[g] & now
                if new != entry.get(g):
                    entry[g] = new
                    todo.append(g)
        return entry

    def callers_of(self, key: str) -> list[tuple[str, int, frozenset]]:
        """(caller, line, locks held there) for each direct call."""
        if not hasattr(self, "_callers"):
            self._callers = defaultdict(list)
            for k, out in self.calls.items():
                for g, ln, held, _ in out:
                    self._callers[g].append((k, ln, held))
        return self._callers[key]

    def before_loop(self, f: Func) -> int:
        """In main and in tasks, what comes before the endless loop is set-up."""
        if f.key not in self.plain and f.key not in self.task:
            return 0
        return next((i[4] for i in flat_loops(f.body) if i[3]), 0)

    # -- variables
    def accesses(self, f: Func, depth: int = 0) -> list[Access]:
        """What this function does to globals and, as `$n`, to what its parameters point at."""
        memo = self.__dict__.setdefault("_acc", {})
        if f.key in memo:
            return memo[f.key]
        memo[f.key] = out = []

        def seen(it, held, polled):
            if it[0] == "acc":
                if not it[2] and it[1] in f.locals:
                    return  # the local pointer itself, not what it points at
                kind, key, path = self.where(f, it[1], it[2])
                if kind == "param" and path.startswith("->"):
                    out.append(Access(f"${f.params.index(key)}", path, it[3], it[4], f.path, f.name, held, it[5], polled))
                elif kind == "global":
                    out.append(Access(key, path, it[3], it[4], f.path, f.name, held, it[5], polled))
            elif it[0] == "call" and it[1] and depth < 4:
                g = self.callee(f, it[1])
                if not g or g.key == f.key or not any(a.base for a in it[2]):
                    return
                for a in self.accesses(g, depth + 1):
                    if a.var[0] != "$" or int(a.var[1:]) >= len(it[2]):
                        continue
                    arg = it[2][int(a.var[1:])]
                    if not arg.base:
                        continue
                    kind, key, path = self.where(f, arg.base, arg.path)
                    through = join(Arg("", "", path, arg.addr), a.path)
                    if kind == "param" and not arg.addr:
                        out.append(Access(f"${f.params.index(key)}", through, a.mode, a.line, a.file, a.func, a.locks | held, a.detail, a.polled, (f.path, it[3])))
                    elif kind == "global":
                        out.append(Access(key, through, a.mode, a.line, a.file, a.func, a.locks | held, a.detail, a.polled, (f.path, it[3])))
        self.walk(f, f.body, frozenset(), seen)
        return out

    def kind_of(self, key: str, path: str) -> Var | None:
        """The declaration a variable and field path lead to. None if it cannot be known."""
        v: Var | None = self.vars.get(key)
        volatile = v.volatile if v else False
        for op, name, idx in re.findall(r"(->|\.)(\w+|\*)|(\[[^\]]*\])", path):
            if v is None:
                return None
            if idx:
                v = Var(**{**v.__dict__, "dims": (v.dims or [None])[1:] or None, "pointer": v.pointer and bool(v.dims)})
                continue
            if name == "*":
                v = Var(**{**v.__dict__, "pointer": False})
                continue
            if op == "->":
                volatile = "volatile" in v.text.split("*")[0]
            v = (self.structs.get(self.resolve(v.type)) or {}).get(name)
            volatile |= bool(v and v.volatile)
        return Var(**{**v.__dict__, "volatile": volatile}) if v else None

    def resolve(self, t: str) -> str:
        t = re.sub(r"\b(struct|union|const|volatile|static|register|__IO|__packed)\b", " ", t).strip()
        for _ in range(6):
            if t in self.structs or t not in self.types or self.types[t] == t:
                break
            t = re.sub(r"\b(struct|union|const|volatile)\b", " ", self.types[t]).strip()
        return t

    def size(self, v: Var, depth: int = 0) -> int | None:
        if v.pointer:
            one = 4
        else:
            t = " ".join(self.resolve(v.type).split())
            one = next((n for p, n in SIZES if re.fullmatch(p, t)), None)
            if one is None and t in self.structs and depth < 4:
                parts = [self.size(x, depth + 1) for x in self.structs[t].values()]
                one = sum(parts) if parts and None not in parts else None
        for d in v.dims or ():
            n = self.number(d)
            one = one * n if one is not None and n is not None else None
        return one

    def number(self, expr: str, depth: int = 0) -> int | None:
        """The value of a constant expression, if macros and arithmetic settle it."""
        expr = re.sub(r"\b(0[xX][0-9a-fA-F]+|\d+)[uUlL]+\b", r"\1", (expr or "").strip())
        for name in set(re.findall(r"\b[A-Za-z_]\w*\b", re.sub(r"0[xX][0-9a-fA-F]+", "", expr))):
            if name not in self.defines or depth > 5:
                return None
            got = self.number(self.defines[name], depth + 1)
            if got is None:
                return None
            expr = re.sub(rf"\b{name}\b", str(got), expr)
        try:
            tree = ast.parse(expr.replace("/", "//"), mode="eval")
            return calc(tree.body)
        except (SyntaxError, ValueError, ZeroDivisionError, RecursionError):
            return None


def around(ctx: Ctx, paths: list[str]) -> list[str]:
    """In a very large repository: the changed files, their folders, what they include, and who defines or calls the same functions."""
    source = {p: (ctx.root / p).read_text("utf-8", "replace") for p in paths if p in ctx.changed}
    folders = {p.rsplit("/", 1)[0] for p in source}
    wanted = {i for t in source.values() for i in re.findall(r'^[ \t]*#[ \t]*include[ \t]+["<]([^">]+)[">]', t, re.M)}
    included = [p for p in paths if p.endswith((".h", ".hpp", ".hh")) and any(p.endswith("/" + i) or p == i for i in wanted if i.split("/")[-1] == p.split("/")[-1])]
    beside = [p for p in paths if p.rsplit("/", 1)[0] in folders]
    public = {m[1] for t in source.values() for m in re.finditer(r"^(?!static\b)[a-zA-Z_][\w \t*]*?\b(\w+)\([^;{]*\)\s*\{", t, re.M)} - {"main"}
    called = {n for t in source.values() for n in re.findall(r"\b([a-z]\w{5,})\s*\(", t)} - set(LOCKS) - public
    called = {n for n in called if not re.match(r"k_|sys_(read|write)|LL_|HAL_|__|mem|str|print|shell_|sizeof|return|switch", n)}

    def grep(pattern: str, kinds: tuple[str, ...]) -> list[str]:
        r = subprocess.run(["grep", "-rlE", *(f"--include=*{k}" for k in kinds), pattern, "."], cwd=ctx.root, capture_output=True, timeout=120)
        have = {x.removeprefix("./") for x in r.stdout.decode("utf-8", "replace").splitlines()}
        return sorted(have & allowed, key=lambda p: (-max(_common(p, q) for q in source), p))

    allowed = set(paths)
    users = grep(rf"\b({'|'.join(sorted(public)[:200])})\b", (".c", ".cpp", ".h")) if public else []
    makers = grep(rf"^[a-z][A-Za-z0-9_ *]*\b({'|'.join(sorted(called)[:300])})\(", (".c", ".cpp")) if called else []
    out = dict.fromkeys([*source, *included, *beside[:NEAR_FILES // 2], *users[:NEAR_FILES // 4], *makers[:NEAR_FILES // 4]])
    return list(out)[:NEAR_FILES]


def _common(a: str, b: str) -> int:
    x, y = a.split("/"), b.split("/")
    return next((i for i, (p, q) in enumerate(zip(x, y, strict=False)) if p != q), min(len(x), len(y)))


STARTUP = re.compile(r"(^|_)(init\w*|setup|configure|deinit)(_|$)|(?<=[a-z0-9])(Init|Setup|Configure|DeInit)(?![a-z])|^(Init|Setup)(?![a-z])")
SIZES = [(r"(u?int64_t|(un)?signed long long( int)?|long long( int)?|double|uint64|int64|u64|s64|float64_t?|UINT64|unsigned long long|vuint64_t)", 8),
         (r"(u?int32_t|(unsigned |signed )?(int|long)( int)?|unsigned|float|uint32|int32|sint32|u32|s32|float32_t?|size_t|uintptr_t|UINT32|ULONG|TickType_t)", 4),
         (r"(u?int16_t|(unsigned |signed )?short( int)?|uint16|int16|sint16|u16|s16)", 2), (r"(u?int8_t|(unsigned |signed )?char|uint8|int8|sint8|u8|s8|bool|_Bool|boolean|byte|BYTE)", 1)]


def calc(n: ast.AST) -> int:
    if isinstance(n, ast.Constant) and isinstance(n.value, int):
        return n.value
    if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
        return -calc(n.operand)
    if isinstance(n, ast.BinOp):
        a, b = calc(n.left), calc(n.right)
        if isinstance(n.op, ast.LShift) and b <= 40:
            return a << b
        ops = {ast.Add: lambda: a + b, ast.Sub: lambda: a - b, ast.Mult: lambda: a * b, ast.FloorDiv: lambda: a // b, ast.Mod: lambda: a % b, ast.RShift: lambda: a >> max(b, 0), ast.BitAnd: lambda: a & b, ast.BitOr: lambda: a | b}
        if type(n.op) in ops:
            return ops[type(n.op)]()
    raise ValueError("not a constant")


def join(a: Arg, path: str) -> str:
    """The path through a pointer that holds `a`: &x and then ->f is x.f."""
    if a.addr and path.startswith("->"):
        rest = path[2:]
        return a.path + ("" if rest.startswith("*") else "." + rest)
    return a.path + path


def flat(items: list):
    for it in items:
        if it[0] == "if":
            yield from flat(it[1]); yield from flat(it[2]); yield from flat(it[3])
        elif it[0] == "loop":
            yield ("wait", it[4]); yield from flat(it[1]); yield from flat(it[2])
        elif it[0] == "scope":
            yield from flat(it[2])
        else:
            yield it


def flat_loops(items: list):
    for it in items:
        if it[0] == "loop":
            yield it
        elif it[0] == "scope":
            yield from flat_loops(it[2])


def in_isr(test: list) -> int:
    return next((i[1] for i in test if i[0] == "isr?"), 0)


def calls_out(items: list) -> bool:
    """Something in here makes the compiler read memory again."""
    return any(i[0] in ("call", "asm") for i in flat(items))

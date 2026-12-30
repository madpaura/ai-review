"""Calls that must not happen where they happen: waiting in an interrupt, waiting under a lock, and returning with a lock held."""
from __future__ import annotations

import re

from .cmodel import C_EXT, IN_ISR, Func, Program, flat
from .common import Ctx, Finding
from .races import program

WAITING = re.compile(r"^(k_sleep|k_msleep|k_usleep|k_yield|k_thread_join|k_mutex_lock|k_condvar_wait|HAL_Delay|vTaskDelay|vTaskDelayUntil|xTaskDelayUntil|osDelay|osDelayUntil|osMutexAcquire|osMutexWait|"
                     r"delay_ms|sleep|usleep|nanosleep|pthread_mutex_lock|xSemaphoreTake|xSemaphoreTakeRecursive|xQueueReceive|xQueuePeek|xQueueSend|xQueueSendToBack|xQueueSendToFront|ulTaskNotifyTake|xTaskNotifyWait|"
                     r"xEventGroupWaitBits|tx_thread_sleep|tx_mutex_get|rt_thread_sleep|OSTimeDlyHMSM|OSSemPend|OSQPend|OSFlagPend|OSMboxPend|rt_thread_mdelay|rt_thread_delay|rt_mutex_take|OSTimeDly|OSMutexPend)$")
TIMED = re.compile(r"^(k_sem_take|k_msgq_(get|put)|k_fifo_get|k_lifo_get|k_queue_get|k_stack_pop|k_mbox_get|k_pipe_(read|write|get|put)|k_event_wait(_all)?|k_poll|k_heap_alloc|k_mem_slab_alloc|k_mutex_lock)$|"
                   r"^(os(MutexAcquire|MutexWait|SemaphoreAcquire|SemaphoreWait|MessageQueueGet|MessageQueuePut|MessageGet|MessagePut|EventFlagsWait|ThreadFlagsWait|MemoryPoolAlloc|SignalWait)|"
                   r"xSemaphoreTake(Recursive)?|xQueue(Receive|Peek|Send|SendToBack|SendToFront)|ulTaskNotifyTake|xTaskNotifyWait|xEventGroupWaitBits|xStreamBuffer(Send|Receive)|xMessageBuffer(Send|Receive)|"
                   r"tx_(mutex_get|semaphore_get|queue_(send|receive|front_send)|event_flags_get|byte_allocate|block_allocate)|"
                   r"rt_(mutex_take|sem_take|mq_recv|mb_recv|mq_send_wait|mb_send_wait|mp_alloc))$")
SLOW = re.compile(r"^(malloc|calloc|realloc|free|printf|puts|sprintf|snprintf)$")
NO_WAIT = re.compile(r"^(K_NO_WAIT|TX_NO_WAIT|RT_WAITING_NO|(\(\s*\w+\s*\)\s*)?0[uUlL]*|pdMS_TO_TICKS\(\s*0\s*\))$")


def waits(it: tuple) -> bool:
    """Can this call put the caller to sleep?"""
    name, args = it[1], it[2]
    if TIMED.match(name):
        return bool(args) and not NO_WAIT.match(args[-1].text)
    if name == "rt_event_recv":  # the timeout is not its last argument
        return len(args) > 3 and not NO_WAIT.match(args[3].text)
    return bool(WAITING.match(name))


def asks_context(ctx: Ctx, f: Func) -> bool:
    """The function itself looks whether it runs in an interrupt."""
    lines = (ctx.root / f.path).read_text("utf-8", "replace").split("\n")[f.line - 1:f.end]
    return bool(IN_ISR.search("\n".join(lines)))


def call_context(ctx: Ctx):
    if not ctx.files(*C_EXT):
        return "no C or C++ changes"
    p = program(ctx)
    in_interrupts(ctx, p)
    for f in p.funcs.values():
        if f.path in ctx.changed:
            under_lock(ctx, p, f)
            left_locked(ctx, p, f)
    return p.note()


def in_interrupts(ctx: Ctx, p: Program) -> None:
    reported: set[tuple[str, int]] = set()
    for root in p.isr:
        todo, seen = [(root, ())], {root}
        while todo:
            k, way = todo.pop()
            f = p.funcs[k]
            if asks_context(ctx, f):
                continue
            for it in flat(f.body):
                if it[0] != "call" or not it[1]:
                    continue
                here = [*way, (f.path, it[3])]
                spot = next((x for x in reversed(here) if ctx.touches(*x)), None)
                slow = not way and bool(SLOW.match(it[1]))
                if spot and spot not in reported and (waits(it) or slow):
                    reported.add(spot)
                    path = " → ".join([f"`{p.funcs[root].name}`", *([f"`{f.name}`"] if way else [])])
                    ctx.add(Finding("call-context", "isr-blocking-call", "embedded", "high" if waits(it) else "medium",
                                    f"`{it[1]}` {'can wait' if waits(it) else 'can take unbounded time'}, but {path} runs in an interrupt{'' if way else ' handler'}.", *spot,
                                    fix="Set a flag, give a semaphore or submit work here, and do the waiting in a thread."))
                g = p.callee(f, it[1])
                if g and g.key not in seen and len(way) < 6 and not waits(it):
                    seen.add(g.key)
                    todo.append((g.key, tuple(here)))


def under_lock(ctx: Ctx, p: Program, f: Func) -> None:
    def seen(it, held, _):
        hard = [x for x in held if x in ("irq", "crit", "irq+fiq") or x.startswith("spin")]
        if it[0] == "call" and it[1] and hard and waits(it) and ctx.affects(f.path, it[3]):
            spin = any(x.startswith("spin") for x in hard)
            ctx.add(Finding("call-context", "sleep-with-lock", "embedded", "high", f"`{it[1]}` can wait while {'a spinlock is held' if spin else 'interrupts are locked'}. "
                            + ("Nothing else can take the lock until then, which can hang the system." if spin else "Either the system stalls, or the scheduler lets other code in and the section is no longer protected."),
                            f.path, it[3], fix="Release the lock before the call, or do not wait.", always=True))
    p.walk(f, f.body, frozenset(), seen)


# ---- returning with a lock held --------------------------------------------------------------

TAKE = {"k_mutex_lock": "k_mutex_unlock", "k_spin_lock": "k_spin_unlock", "irq_lock": "irq_unlock", "k_sched_lock": "k_sched_unlock", "taskENTER_CRITICAL": "taskEXIT_CRITICAL", "portENTER_CRITICAL": "portEXIT_CRITICAL",
        "vTaskSuspendAll": "xTaskResumeAll", "xSemaphoreTake": "xSemaphoreGive", "xSemaphoreTakeRecursive": "xSemaphoreGiveRecursive", "osMutexAcquire": "osMutexRelease", "k_sem_take": "k_sem_give",
        "pthread_mutex_lock": "pthread_mutex_unlock", "tx_mutex_get": "tx_mutex_put", "__disable_irq": "__enable_irq", "spin_lock_irqsave": "spin_unlock_irqrestore", "rt_mutex_take": "rt_mutex_release", "OSMutexPend": "OSMutexPost",
        "osMutexWait": "osMutexRelease", "rt_hw_interrupt_disable": "rt_hw_interrupt_enable", "rt_enter_critical": "rt_exit_critical", "OS_ENTER_CRITICAL": "OS_EXIT_CRITICAL", "CPU_CRITICAL_ENTER": "CPU_CRITICAL_EXIT",
        "noInterrupts": "interrupts", "cli": "sei"}


def pairs_in(names: set[str]) -> dict[str, str]:
    """{take: give} for the locks these calls use."""
    pairs = {a: b for a, b in TAKE.items() if a in names and b in names}
    if "__disable_irq" in names and "__enable_irq" not in names and "__set_PRIMASK" in names:
        pairs["__disable_irq"] = "__set_PRIMASK"
    for n in names:  # wrappers of the project's own, such as net_context_lock and net_context_unlock
        m = re.fullmatch(r"(\w*?_?)(lock|acquire|enter_critical)(\w*)", n)
        if m and n not in pairs and not n.startswith(("k_", "irq_")):
            other = m[1] + {"lock": "unlock", "acquire": "release", "enter_critical": "exit_critical"}[m[2]] + m[3]
            if other in names:
                pairs[n] = other
    return pairs


def left_locked(ctx: Ctx, p: Program, f: Func) -> None:
    pairs = pairs_in({it[1] for it in flat(f.body) if it[0] == "call"})
    for a, b in pairs.items():
        for key in {lock_key(it) for it in flat(f.body) if it[0] == "call" and it[1] == a}:
            gives = [it[3] for it in flat(f.body) if it[0] == "call" and it[1] == b and same(lock_key(it), key, a)]
            for ln, taken in exits(f.body, a, b, key):
                if any(g > ln for g in gives) and ctx.affects(f.path, ln):
                    ctx.add(Finding("call-context", "lock-not-released", "static", "high", f"`{f.name}` returns here with `{a}` from line {taken} still held. The other ways out call `{b}`.", f.path, ln,
                                    fix=f"Call `{b}` before this return, or jump to the code that does.", always=True))


def lock_key(it: tuple) -> str:
    return it[2][0].text if it[2] else ""


def same(given: str, taken: str, take: str) -> bool:
    return take in ("irq_lock", "taskENTER_CRITICAL", "portENTER_CRITICAL", "__disable_irq", "rt_hw_interrupt_disable") or not given or not taken or given == taken


def exits(items: list, a: str, b: str, key: str) -> list[tuple[int, int]]:
    """Returns that are certainly reached with the lock held: (line, line of the lock)."""
    out: list[tuple[int, int]] = []

    def walk(items: list, held: int, result: str) -> tuple[int, str, bool]:
        """(line where the lock was taken or 0, variable with the result of taking it, control goes on)"""
        for i, it in enumerate(items):
            if it[0] == "call" and it[1] == a and lock_key(it) == key:
                held = it[3]
                nxt = items[i + 1] if i + 1 < len(items) else None
                result = nxt[1] if nxt and nxt[0] == "acc" and nxt[3] != "r" and nxt[4] == held else ""
            elif it[0] == "call" and it[1] == b and same(lock_key(it), key, a):
                held = 0
            elif it[0] == "ret":
                if held:
                    out.append((it[1], held))
                return 0, "", False
            elif it[0] == "end":
                return held, result, False
            elif it[0] == "if":
                inner = list(flat(it[1]))
                tested = any(x[0] == "call" and x[1] == a for x in inner) or bool(result) and any(x[0] == "acc" and x[1] == result for x in inner)
                held, result, _ = walk(it[1], held, result)
                if tested:  # the branch may be the one where taking the lock failed
                    walk_h, _, go = walk(it[2], 0, "")
                    held = held if not go else min(held, walk_h or held)
                    if it[3]:
                        held = walk(it[3], held, "")[0]
                    result = ""
                    continue
                h1, _, g1 = walk(it[2], held, result)
                if not it[1] and not it[3]:  # a case of a switch
                    held = min(held, h1)
                    continue
                h2, _, g2 = walk(it[3], held, result) if it[3] else (held, result, True)
                held = min(h1, h2) if g1 and g2 else h1 if g1 else h2 if g2 else 0
                if not g1 and not g2:
                    return held, result, False
            elif it[0] == "loop":
                held, result, _ = walk(it[1], held, result)
                h, _, go = walk(it[2], held, result)
                held = min(held, h) if go else held
            elif it[0] == "scope":
                held, result, go = walk(it[2], held, result)
                if not go:
                    return held, result, False
        return held, result, True

    walk(items, 0, "")
    return out

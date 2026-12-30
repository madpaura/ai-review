"""Who turns source text into nodes and edges: the Python code here, or the optional program written in Blood (graph_blood/).

Both give the same graph. The Blood program gets source text on standard input and nothing else: an empty environment, so no
tokens, and it is built without access to files or the network. If it is missing or fails, Python does the rest of the job.
"""
from __future__ import annotations

import array
import json
import logging
import shutil
import struct
import subprocess
import threading

from .. import jobs
from . import graph as G
from . import parse as P

log = logging.getLogger(__name__)
PROGRAM = "ai-review-graph"
LIMIT = 120  # seconds for one answer
LANGUAGES = ("c", "cpp", "python", "javascript", "typescript", "tsx", "go", "java")  # the order of Grammar.open in symbols.blood
KINDS = ("defines", "calls", "includes", "uses")  # the numbers in link.blood


class BloodError(RuntimeError):
    pass


class Blood:
    """The running program. One request at a time: a length, then that many bytes, both ways."""

    def __init__(self, program: str):
        self.p = subprocess.Popen([program], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env={}, cwd="/")

    def close(self) -> None:
        self.p.kill()
        self.p.communicate()

    def ask(self, *parts: bytes) -> bytes:
        late = threading.Timer(LIMIT, self.p.kill)
        late.start()
        try:
            self.p.stdin.write(struct.pack("<I", sum(map(len, parts))))
            for x in parts:
                self.p.stdin.write(x)
            self.p.stdin.flush()
            head = self.p.stdout.read(4)
            size = struct.unpack("<I", head)[0] if len(head) == 4 else 0
            got = self.p.stdout.read(size)
        except OSError as e:
            raise BloodError(str(e)) from None
        finally:
            late.cancel()
        if len(head) < 4 or len(got) < size:
            raise BloodError(f"it stopped with code {self.p.wait()}")
        return got

    def parse(self, path: str, source: str) -> list[P.Parsed]:
        lang = P.language(path)
        top = P.Parsed("file", path, 1, source.count("\n") + 1, "", "")
        if not lang:
            return [top]
        data = source.encode()
        got = json.loads(self.ask(b"P", bytes([LANGUAGES.index(lang)]), data))
        top.refs = got["imports"]
        return [top, *(P.Parsed(kind, name, line, end, sig, data[a:b].decode("utf-8", "replace"), refs)
                       for kind, name, line, end, sig, a, b, refs in got["symbols"])]

    def link(self, nodes) -> set[tuple[int, int, str]]:
        paths: dict[str, int] = {}
        at = [paths.setdefault(n.path, len(paths)) for n in nodes]
        sent = {"paths": list(paths), "kind": "".join({"file": "f", "type": "t"}.get(n.kind, "c") for n in nodes),
                "name": [n.name for n in nodes], "path": at, "refs": [n.refs for n in nodes]}
        got = array.array("I", self.ask(b"L", json.dumps(sent, ensure_ascii=False).encode()))
        ids = [n.id for n in nodes]
        return {(ids[a], ids[b], KINDS[k]) for a, b, k in zip(got[::3], got[1::3], got[2::3], strict=True)}


class Builder:
    def __init__(self, blood: bool = False):
        self.blood: Blood | None = None
        if blood:
            try:
                if not (program := shutil.which(PROGRAM)):
                    raise BloodError("it is not in this image. Build with BLOOD_GRAPH=on")
                self.blood = Blood(program)
            except (BloodError, OSError) as e:
                self._fall_back(e)

    def __enter__(self) -> Builder:
        return self

    def __exit__(self, *_) -> None:
        if self.blood:
            self.blood.close()

    @property
    def name(self) -> str:
        return "Blood" if self.blood else "Python"

    def _fall_back(self, why: Exception) -> None:
        log.warning("the Blood graph builder failed: %s", why)
        jobs.note(f"The Blood graph builder cannot be used: {why}. Python builds the graph instead.", "warning")
        if self.blood:
            self.blood.close()
        self.blood = None

    def _try(self, what: str, *args):
        if self.blood:
            try:
                return getattr(self.blood, what)(*args)
            except (BloodError, ValueError, KeyError, IndexError, TypeError) as e:  # stopped, or an answer that makes no sense
                self._fall_back(e if isinstance(e, BloodError) else BloodError(f"its answer cannot be read ({type(e).__name__})"))
        return None

    def parse(self, path: str, source: str) -> list[P.Parsed]:
        got = self._try("parse", path, source)
        return P.parse(path, source) if got is None else got

    def link(self, nodes) -> set[tuple[int, int, str]]:
        got = self._try("link", nodes)
        return G.link(nodes) if got is None else got

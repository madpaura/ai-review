"""The optional graph builder written in Blood. The comparison with Python needs the program, and is skipped without it."""
import shutil
import stat
from types import SimpleNamespace

import pytest

from ai_review.gitops import Blobs, GitError
from ai_review.knowledge import builder, graph, parse

need = pytest.mark.skipif(not shutil.which(builder.PROGRAM), reason="ai-review-graph is not built")

SAMPLES = {
    "drv/uart.h": "#ifndef U\n#define U\n#include <stdint.h>\ntypedef struct uart { int x; } uart_t;\nint uart_send(uart_t *u, uint8_t b);\n#define UART_BIT(n) (1u << (n))\n#endif\n",
    "drv/uart.c": '#include "uart.h"\n#include "../lib/ring.h"\n__attribute__((section(".itcm"))) static int *peek(uart_t *u) { return &u->x; }\nint uart_send(uart_t *u, uint8_t b)\n{\n    ring_put(peek(u), b); ring_put(0, 1);\n    return UART_BIT(3);\n}\n',
    "lib/ring.h": "int ring_put(int *r, int v);\n",
    "lib/ring.c": '#include "ring.h"\nint ring_put(int *r, int v) { return helper(v); }\nstatic int helper(int v) { return v; }\n',
    "sim/ring.c": "int ring_put(int *r, int v) { return 0; }\nint broken( { if (\n",
    "app/k.cpp": '#include "drv/uart.h"\ntemplate <class T> class K { void m() { n<int>(); this->q(); } };\nint ns::K::q() { auto s = "é漢"; return new Foo(s); }\nK::~K() {}\n',
    "t/a.py": "from lib.ring import x\nimport os, sys\n@dec\ndef f(a):\n    self.g()\n    é.café()\nclass C(B):\n    def h(self): return f(1)\n",
    "t/a.js": "import x from './b';\nconst go = (x) => run(x);\nconst n = 3;\nclass Q { z() { new W(); } }\n",
    "t/a.ts": "export const go = (x: number): Foo => run(x);\ninterface Z { a: string }\ntype Y = Z;\n",
    "t/a.tsx": "const V = () => <div onClick={() => hit()}>x</div>;\n",
    "t/a.go": 'package a\nimport "fmt"\ntype S struct{ x int }\nfunc (s *S) M() { fmt.Println(s.x) }\n',
    "t/A.java": "import java.util.List;\nclass A { A() {} int f() { return new B().g(); } enum E { X } }\n",
    "t/odd.c": "\r\nint\x1c a\u00a0(void)\u2028{ b (); }\n/* \ufffd */ struct { int y; } anon;\n",
    "t/empty.c": "",
    "t/long.c": "int big(void) {\n" + "    é(1); step_%d();\n" * 900 + "}\n",
}


def nodes():
    out = []
    for path, src in SAMPLES.items():
        out += [SimpleNamespace(id=7 * (len(out) + i) + 3, kind=n.kind, name=n.name, path=path, refs=n.refs) for i, n in enumerate(parse.parse(path, src))]
    return out


@need
@pytest.mark.parametrize("path", SAMPLES)
def test_blood_reads_a_file_as_python_does(path):
    with builder.Builder(True) as b:
        assert b.parse(path, SAMPLES[path]) == parse.parse(path, SAMPLES[path])
        assert b.name == "Blood"


@need
def test_blood_links_as_python_does():
    with builder.Builder(True) as b:
        assert b.link(nodes()) == graph.link(nodes()) and b.link([]) == set()
        assert b.name == "Blood"


@need
def test_the_program_gets_no_environment(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    with builder.Builder(True) as b, open(f"/proc/{b.blood.p.pid}/environ", "rb") as f:
        assert f.read() == b""


def fake_program(tmp_path, monkeypatch, body):
    f = tmp_path / builder.PROGRAM
    f.write_text("#!/bin/sh\n" + body)
    f.chmod(f.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")


@pytest.mark.parametrize("body", ["exit 3\n", "head -c 6 >/dev/null; printf '\\002\\000\\000\\000{}'; sleep 5\n", "head -c 6 >/dev/null; printf '\\377\\000\\000\\000{'\n", None, "exec sleep 60\n"])
def test_python_takes_over_when_blood_is_missing_or_fails(tmp_path, monkeypatch, body):
    said = []
    monkeypatch.setattr(builder.jobs, "note", lambda text, level="info": said.append((level, text)))
    monkeypatch.setattr(builder, "LIMIT", 1)
    if body is None:
        monkeypatch.setenv("PATH", str(tmp_path))
    else:
        fake_program(tmp_path, monkeypatch, body)
    with builder.Builder(True) as b:
        assert b.parse("lib/ring.c", SAMPLES["lib/ring.c"]) == parse.parse("lib/ring.c", SAMPLES["lib/ring.c"])
        assert b.link(nodes()) == graph.link(nodes())
        assert b.name == "Python"
    assert len(said) == 1 and said[0][0] == "warning"


def test_python_is_the_default():
    with builder.Builder() as b:
        assert b.blood is None and b.name == "Python"


def test_index_gives_one_graph_either_way(project, tmp_path):
    from fakes import sh

    from ai_review.db import Edge, Node, session
    for p, t in SAMPLES.items():
        (tmp_path / p).parent.mkdir(exist_ok=True)
        (tmp_path / p).write_bytes(t.encode())
    (tmp_path / "drv" / "latin.c").write_bytes(b"int l(void) { return m(\"\xe9\"); }\n")
    sh("git", "init", "-q", cwd=tmp_path); sh("git", "add", "-A", cwd=tmp_path); sh("git", "commit", "-qm", "1", cwd=tmp_path)
    head = sh("git", "rev-parse", "HEAD", cwd=tmp_path)

    def build(blood):
        from sqlalchemy import select

        from ai_review.db import Project
        with session() as s:
            s.get(Project, project).graph_sha = ""
        got = graph.index(project, tmp_path, head, blood=blood)
        with session() as s:
            ns = {n.id: (n.kind, n.name, n.path, n.line, n.end_line, n.signature, n.body, tuple(n.refs)) for n in s.scalars(select(Node).where(Node.project_id == project))}
            return got["builder"], sorted(ns.values()), sorted((ns[e.src], ns[e.dst], e.kind) for e in s.scalars(select(Edge).where(Edge.project_id == project)))

    a, b = build(False), build(True)
    assert a[0] == "Python" and b[0] == ("Blood" if shutil.which(builder.PROGRAM) else "Python")
    assert a[1:] == b[1:] and len(a[1]) > 25 and any("\ufffd" in n[6] for n in a[1])


def test_blobs_reads_many_files_and_says_what_is_missing(tmp_path):
    from fakes import sh
    (tmp_path / "a").write_bytes(b"one\n\xff"); (tmp_path / "b").write_bytes(b"")
    sh("git", "init", "-q", cwd=tmp_path); sh("git", "add", "-A", cwd=tmp_path)
    ids = [sh("git", "hash-object", x, cwd=tmp_path) for x in "ab"]
    with Blobs(tmp_path) as blobs:
        assert [blobs.read(i) for i in (*ids, ids[0])] == ["one\n\ufffd", "", "one\n\ufffd"]
        with pytest.raises(GitError):
            blobs.read("0" * 40)
    assert blobs.p.returncode is not None

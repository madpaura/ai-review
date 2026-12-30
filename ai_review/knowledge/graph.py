"""The code graph: indexing a branch, and finding what matters for a change.

Nodes are files, functions, types and macros. Edges are defines, calls, includes and uses. Retrieval starts at the
changed symbols and spreads over the edges, then blends that with word search, so a caller three files away is
found even when it shares no words with the diff.
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import networkx as nx
from sqlalchemy import delete, insert, select

from .. import jobs
from ..db import Edge, Node, Project, session
from ..gitops import Blobs, FileDiff, git, read_file
from . import parse as P

MAX_FILES = 20000


def index(project_id: int, repo: Path, sha: str, quiet: bool = False, blood: bool = False) -> dict:
    """Bring the graph up to `sha`. Only files that changed since the last index are parsed again.

    `blood` lets the program written in Blood parse and link, which gives the same graph.
    """
    from .builder import Builder  # it needs `link` from here
    with Builder(blood) as b:
        return _index(project_id, repo, sha, quiet, b)


def _index(project_id: int, repo: Path, sha: str, quiet: bool, builder) -> dict:
    with session() as s:
        old = s.get(Project, project_id).graph_sha
    listing = {}
    for row in git(["ls-tree", "-r", "-l", "-z", sha], repo).split("\0"):
        if row:
            meta, path = row.split("\t", 1)
            mode, kind, blob, size = meta.split()
            if kind == "blob" and mode != "120000" and P.language(path) and int(size) < 1_000_000:
                listing[path] = blob
    todo, gone = set(list(listing)[:MAX_FILES]), None
    if old:
        try:
            changed = {p for p in git(["diff", "--name-only", "--no-renames", "-z", old, sha], repo).split("\0") if p}
            gone, todo = changed, {p for p in changed if p in listing}
        except Exception:  # the old commit is gone after a force push: index everything
            old = ""
    rows = []
    if not quiet:
        jobs.note(f"{len(todo)} of {len(listing)} source files to read.")
    with Blobs(repo) as blobs:
        for n, path in enumerate(sorted(todo)):
            if not quiet and n % 25 == 0:
                jobs.checkpoint()
                jobs.progress(f"Reading {path}", n, len(todo))
            rows += [dict(project_id=project_id, kind=n.kind, name=n.name[:300], path=path, line=n.line, end_line=n.end_line,
                          signature=n.signature, body=n.body, refs=n.refs[:300]) for n in builder.parse(path, blobs.read(listing[path]))]
    if not quiet:
        jobs.progress("Linking the symbols", len(todo), len(todo))
    with session() as s:
        s.execute(delete(Edge).where(Edge.project_id == project_id))
        q = delete(Node).where(Node.project_id == project_id)
        if gone is not None and old:
            for chunk in _chunks(sorted(gone), 500):
                s.execute(q.where(Node.path.in_(chunk)))
        else:
            s.execute(q)
        for chunk in _chunks(rows, 1000):
            s.execute(insert(Node), chunk)
    # Linking takes minutes on a large repository, so the database is not locked meanwhile. If it stops here, the next index does it again.
    with session() as s:
        nodes = s.execute(select(Node.id, Node.kind, Node.name, Node.path, Node.refs).where(Node.project_id == project_id)).all()
    edges = builder.link(nodes)
    groups = communities([n.id for n in nodes], edges)
    with session() as s:
        s.execute(delete(Edge).where(Edge.project_id == project_id))
        for chunk in _chunks([dict(project_id=project_id, src=a, dst=b, kind=k) for a, b, k in edges], 2000):
            s.execute(insert(Edge), chunk)
        for chunk in _chunks([dict(id=i, community=c) for i, c in groups.items()], 1000):
            s.bulk_update_mappings(Node, chunk)
        s.get(Project, project_id).graph_sha = sha
    return {"files_parsed": len(todo), "nodes": len(nodes), "edges": len(edges), "communities": len(set(groups.values())), "builder": builder.name}


def _chunks(items: list, n: int):
    for i in range(0, len(items), n):
        yield items[i:i + n]


def link(nodes) -> set[tuple[int, int, str]]:
    """Resolve names to nodes. A name with several definitions is linked to the closest one, or not at all."""
    files = {n.path: n.id for n in nodes if n.kind == "file"}
    by_tail: dict[str, list[str]] = defaultdict(list)
    for p in files:
        by_tail[PurePosixPath(p).name].append(p)
        by_tail[PurePosixPath(p).stem].append(p)
    defs: dict[str, list] = defaultdict(list)
    edges: set[tuple[int, int, str]] = set()
    seen: dict[str, set[str]] = defaultdict(set)
    for n in nodes:
        if n.kind == "file":
            for r in n.refs:
                hits = [p for p in by_tail.get(PurePosixPath(r).name, ()) if p != n.path and (p.endswith(r) or str(PurePosixPath(p).with_suffix("")).endswith(r.lstrip("./")))]
                if len(hits) >= 1:
                    best = max(hits, key=lambda p: _shared(p, n.path))
                    seen[n.path].add(best)
                    edges.add((n.id, files[best], "includes"))
        else:
            defs[n.name].append(n)
            if n.path in files:
                edges.add((files[n.path], n.id, "defines"))
    for n in nodes:
        if n.kind == "file":
            continue
        for r in n.refs:
            hits = [d for d in defs.get(r, ()) if d.id != n.id]
            stems = {str(PurePosixPath(p).with_suffix("")) for p in seen[n.path]}
            near = [d for d in hits if d.path == n.path] or [d for d in hits if d.path in seen[n.path] or str(PurePosixPath(d.path).with_suffix("")) in stems]
            pick = near or (hits if len(hits) <= 2 else [])
            for d in pick[:3]:
                edges.add((n.id, d.id, "uses" if d.kind == "type" else "calls"))
    return edges


def _shared(a: str, b: str) -> int:
    x, y = a.split("/"), b.split("/")
    return next((i for i, (p, q) in enumerate(zip(x, y, strict=False)) if p != q), min(len(x), len(y)))


def communities(ids: list[int], edges) -> dict[int, int]:
    g = nx.Graph()
    g.add_nodes_from(ids)
    g.add_edges_from((a, b) for a, b, _ in edges)
    found = sorted(nx.community.louvain_communities(g, seed=1), key=lambda c: (-len(c), min(c))) if g.number_of_edges() else []
    return {i: n for n, c in enumerate(found) for i in c}


# ---- word search -----------------------------------------------------------------------------

def words(text: str) -> list[str]:
    out = []
    for w in re.findall(r"[A-Za-z_][A-Za-z0-9_]+|[A-Z]+-\d+", text):
        out.append(w.lower())
        parts = [p.lower() for p in re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", w)]
        if len(parts) > 1:
            out += parts
    return out


class BM25:
    def __init__(self, docs: dict[int, str]):
        self.tf = {i: Counter(words(t)) for i, t in docs.items()}
        self.len = {i: sum(c.values()) for i, c in self.tf.items()}
        self.avg = sum(self.len.values()) / max(len(docs), 1) or 1
        self.df = Counter(w for c in self.tf.values() for w in c)

    def search(self, query: str, n: int = 20) -> list[tuple[int, float]]:
        score: dict[int, float] = defaultdict(float)
        for w in set(words(query)):
            if w in self.df:
                idf = math.log(1 + (len(self.tf) - self.df[w] + 0.5) / (self.df[w] + 0.5))
                for i, c in self.tf.items():
                    if c[w]:
                        score[i] += idf * c[w] * 2.5 / (c[w] + 1.5 * (0.25 + 0.75 * self.len[i] / self.avg))
        return sorted(score.items(), key=lambda t: -t[1])[:n]


# ---- retrieval -------------------------------------------------------------------------------

@dataclass
class Touched:
    name: str
    path: str
    line: int
    kind: str
    before: str = ""  # signature on the base branch
    after: str = ""
    state: str = "modified"  # added | removed | modified


def touched(diffs: list[FileDiff], base: Path, head: Path) -> list[Touched]:
    """Symbols this change adds, removes or edits, with both signatures."""
    out = []
    for d in diffs:
        if not P.language(d.path):
            continue
        before = read_file(base, d.old_path or d.path) if d.status != "added" else None
        after = read_file(head, d.path) if d.status != "deleted" else None
        old = {n.name: n for n in P.parse(d.path, before)[1:]} if before is not None else {}
        new = {n.name: n for n in P.parse(d.path, after)[1:]} if after is not None else {}
        for name, n in new.items():
            was = old.get(name)
            if was is None:
                out.append(Touched(name, d.path, n.line, n.kind, "", n.signature, "added"))
            elif was.body != n.body:
                out.append(Touched(name, d.path, n.line, n.kind, was.signature, n.signature))
        out += [Touched(n.name, d.path, 0, n.kind, n.signature, "", "removed") for name, n in old.items() if name not in new]
    return out


class Graph:
    """One project's graph in memory for the length of a job."""

    def __init__(self, project_id: int):
        with session() as s:
            self.nodes: dict[int, Node] = {n.id: n for n in s.scalars(select(Node).where(Node.project_id == project_id))}
            edges = s.execute(select(Edge.src, Edge.dst, Edge.kind).where(Edge.project_id == project_id)).all()
        self.out: dict[int, list] = defaultdict(list)
        self.into: dict[int, list] = defaultdict(list)
        for a, b, k in edges:
            self.out[a].append((b, k)); self.into[b].append((a, k))
        self.by_name: dict[str, list[Node]] = defaultdict(list)
        for n in self.nodes.values():
            if n.kind != "file":
                self.by_name[n.name].append(n)
        self._bm: BM25 | None = None

    def callers(self, node_id: int) -> list[Node]:
        return sorted([self.nodes[a] for a, k in self.into[node_id] if k in ("calls", "uses")], key=lambda n: (n.path, n.line))

    def callees(self, node_id: int) -> list[Node]:
        return sorted([self.nodes[b] for b, k in self.out[node_id] if k in ("calls", "uses")], key=lambda n: (n.path, n.line))

    def neighbours(self, touched: list[Touched]) -> set[str]:
        """Names one call or use away from the changed symbols."""
        ids = [n.id for t in touched for n in self.by_name.get(t.name, ()) if n.path == t.path]
        return {x.name for i in ids for x in (*self.callers(i), *self.callees(i))} - {t.name for t in touched}

    def impact(self, touched: list[Touched], changed: set[str]) -> list[dict]:
        """Callers in files this change does not touch, for symbols whose signature changed or that are gone."""
        out = []
        for t in touched:
            if t.kind == "type" or t.state == "added" or (t.state == "modified" and t.before == t.after):
                continue
            for n in self.by_name.get(t.name, ()):
                users = [c for c in self.callers(n.id) if c.path not in changed] if n.path in changed else []
                if users:
                    out.append({"symbol": t.name, "path": t.path, "line": t.line, "state": t.state, "before": t.before, "after": t.after,
                                "callers": [f"{c.path}:{c.line} {c.name}" for c in users[:10]], "count": len(users)})
        return out

    def spread(self, seeds: list[int], rounds: int = 12, damping: float = 0.75) -> dict[int, float]:
        """Personalised PageRank from the seeds over the undirected graph. Calls count most."""
        if not seeds:
            return {}
        weight = {"calls": 1.0, "uses": 0.6, "includes": 0.25, "defines": 0.15}
        start = {i: 1 / len(seeds) for i in seeds}
        rank = dict(start)
        for _ in range(rounds):
            nxt: dict[int, float] = defaultdict(float)
            for i, r in rank.items():
                links = [(b, weight[k]) for b, k in self.out[i]] + [(a, weight[k]) for a, k in self.into[i]]
                total = sum(w for _, w in links)
                for j, w in links:
                    nxt[j] += damping * r * w / total
            for i, v in start.items():
                nxt[i] += (1 - damping) * v
            rank = nxt
        return rank

    def relevant(self, touched: list[Touched], query: str, changed: set[str], limit: int = 24) -> list[Node]:
        """Unchanged code that matters for this change: graph rank and word rank, fused by position."""
        seeds = [n.id for t in touched for n in self.by_name.get(t.name, ()) if n.path == t.path]
        near = self.spread(seeds or [n.id for n in self.nodes.values() if n.path in changed and n.kind == "file"])
        if self._bm is None:
            self._bm = BM25({i: f"{n.name} {n.path} {n.signature} {n.body}" for i, n in self.nodes.items() if n.kind != "file"})
        fused: dict[int, float] = defaultdict(float)
        # New symbols have no node yet, so also start from what they call through the word search.
        for weight, ranked in ((2.0, sorted(near.items(), key=lambda t: -t[1])[:80]), (1.0, self._bm.search(query, 40))):
            for pos, (i, _) in enumerate(r for r in ranked if self.nodes[r[0]].kind != "file" and self.nodes[r[0]].path not in changed):
                fused[i] += weight / (30 + pos)
        return [self.nodes[i] for i, _ in sorted(fused.items(), key=lambda t: -t[1])[:limit]]

    def describe(self, name: str) -> str:
        """Everything the graph knows about a name, for the model's lookup tool."""
        out = []
        for n in self.by_name.get(name, ())[:4]:
            show = lambda ns: ", ".join(f"{x.name} ({x.path}:{x.line})" for x in ns[:20]) or "none found"  # noqa: E731
            out.append(f"{n.kind} {n.name} at {n.path}:{n.line}\ncalled or used by: {show(self.callers(n.id))}\ncalls or uses: {show(self.callees(n.id))}\n{n.body}")
        return "\n\n".join(out)

    def groups(self, limit: int = 12) -> list[dict]:
        by: dict[int, list[Node]] = defaultdict(list)
        for n in self.nodes.values():
            if n.community >= 0:
                by[n.community].append(n)
        out = []
        for c, ns in sorted(by.items(), key=lambda t: -len(t[1]))[:limit]:
            core = sorted((n for n in ns if n.kind != "file"), key=lambda n: -(len(self.into[n.id]) + len(self.out[n.id])))
            if core:
                out.append({"id": c, "size": len(ns), "files": sorted({n.path for n in ns})[:12], "symbols": [n.name for n in core[:12]]})
        return out

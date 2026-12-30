"""One review, from the webhook to the comments on the pull request."""
from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import re
import time
from contextlib import contextmanager
from fnmatch import fnmatch
from pathlib import Path

from sqlalchemy import select

from . import extras, gitops, jobs, learn, prompts, render, review, sandbox, scope, style
from .config import settings
from .db import FindingRow, Learning, Project, PullRequest, Run, WikiPage, now, session
from .knowledge import graph as kg
from .knowledge import wiki
from .knowledge.cite import Library
from .knowledge.sources import TICKET, Atlassian
from .llm import LLM, LLMUnavailable
from .providers import PR, Inline, Provider, ProviderError, Silent, connect
from .schema import ProjectSettings, Prompts, rank, split_logins
from .security import unseal

log = logging.getLogger(__name__)


def open_project(project_id: int) -> tuple[Project, ProjectSettings, dict, Provider]:
    with session() as s:
        p = s.get(Project, project_id)
    cfg, secrets = scope.of(p), split_logins(unseal(p.secrets))
    host = connect(p.provider, p.repo, secrets, cfg.api_url)
    return p, cfg, secrets, Silent(host) if cfg.features.silent else host


@contextmanager
def repo_lock(project_id: int):
    """Fetching and indexing touch shared state, so one job per project does them at a time."""
    d = settings.data_dir / "locks"
    d.mkdir(parents=True, exist_ok=True)
    with (d / str(project_id)).open("w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def index_project(project_id: int) -> dict:
    p, cfg, _, host = open_project(project_id)
    branch = cfg.branch or gitops.default_branch(host)
    jobs.progress(f"Waiting for the repository, then fetching {branch}", 0, 0)
    with repo_lock(project_id):
        jobs.checkpoint()
        repo, _, sha = gitops.fetch(project_id, host, branch=branch)
        jobs.note(f"Fetched {branch} at {sha[:10]}.")
        got = kg.index(project_id, repo, sha, blood=cfg.features.blood_graph)
        with session() as s:
            s.get(Project, project_id).graph_branch = branch
    jobs.note(", ".join(f"{v} {k}" for k, v in got.items() if isinstance(v, int)) + f". Built with {got['builder']}.")
    return got


def upsert_pr(project_id: int, pr: PR) -> PullRequest:
    with session() as s:
        row = s.scalar(select(PullRequest).where(PullRequest.project_id == project_id, PullRequest.number == pr.number))
        if not row:
            row = PullRequest(project_id=project_id, number=pr.number)
            s.add(row)
        row.title, row.author, row.url, row.state = pr.title, pr.author, pr.url, pr.state
        if pr.state == "open":
            row.closed_at = None
        s.flush()
        return row


def review_pr(project_id: int, number: int, forced: bool = False, trial: dict | None = None) -> int | None:
    """`trial` holds prompts to try: the result is only shown in the dashboard, and nothing is posted or remembered."""
    p, cfg, secrets, host = open_project(project_id)
    if trial is not None:
        cfg.prompts, cfg.gate.enabled, forced = Prompts.model_validate(trial), False, True
    pr = host.get_pr(number)
    pr.body = render.own_words(pr.body)
    row = upsert_pr(project_id, pr)
    if (pr.state != "open" and trial is None) or (not forced and (row.paused or (pr.draft and not cfg.review.drafts))):
        return None
    with session() as s:
        done = s.scalar(select(Run.id).where(Run.pr_id == row.id, Run.head_sha == pr.head_sha, Run.status == "done"))
        if done and not forced:
            return None  # e.g. only the title was edited
        run = Run(project_id=project_id, pr_id=row.id, job_id=jobs.current() or None, head_sha=pr.head_sha, summary={"trial": True} if trial is not None else {})
        s.add(run)
        s.flush()
    link = f"{settings.public_url}/#/runs/{run.id}"
    if cfg.gate.enabled:
        host.status(pr.head_sha, "pending", "Review in progress", link)
    work = settings.data_dir / "work" / str(run.id)
    try:
        Reviewer(p, cfg, secrets, host, pr, row, run.id, work).go(trial is not None)
        return run.id
    except jobs.Stopped:
        with session() as s:
            r = s.get(Run, run.id)
            if r:
                r.status, r.finished_at = "cancelled", now()
        if cfg.gate.enabled:
            host.status(pr.head_sha, "failure", "The review was cancelled.", link)
        raise
    except Exception as e:
        log.exception("run %s failed", run.id)
        with session() as s:
            r = s.get(Run, run.id)
            r.status, r.error, r.finished_at = "failed", f"{type(e).__name__}: {e}"[:2000], now()
        if cfg.gate.enabled:
            host.status(pr.head_sha, "failure", "The review could not finish. See the report.", link)
        raise
    finally:
        sandbox.cleanup(work, cfg)
        gitops.remove(work)


class Reviewer:
    def __init__(self, project: Project, cfg: ProjectSettings, secrets: dict, host: Provider, pr: PR, row: PullRequest, run_id: int, work: Path):
        self.project, self.cfg, self.secrets, self.host, self.pr, self.row, self.run_id, self.work = project, cfg, secrets, host, pr, row, run_id, work
        self.tools: list[dict] = []
        self.metrics: dict = {}
        self.notes: list[str] = []
        self.ran: set[str] = set()  # tools that finished, so a missing finding means it was fixed
        self.unsure: set[str] = set()  # tools that did not
        self.described: review.Described | None = None

    # -- the steps
    def go(self, trial: bool = False) -> None:
        t0 = time.time()
        pid = self.project.id
        self.step(0, "Fetching the code")
        with repo_lock(pid):
            repo, self.base_sha, head_sha = gitops.fetch(pid, self.host, self.pr)
            self.pr.head_sha = head_sha
            tip = gitops.git(["rev-parse", f"refs/ai-review/base/{self.pr.base_ref}"], repo).strip()
            with session() as s:
                was, home = s.execute(select(Project.graph_sha, Project.graph_branch).where(Project.id == pid)).one()
            home = self.cfg.branch or home
            kg.index(pid, repo, tip, quiet=True, blood=self.cfg.features.blood_graph)
            graph = kg.Graph(pid)
            if was and home and home != self.pr.base_ref:  # the project's graph stays on its own branch
                kg.index(pid, repo, was, quiet=True, blood=self.cfg.features.blood_graph)
        self.head, self.base = self.work / "head", self.work / "base"
        gitops.export(repo, head_sha, self.head)
        gitops.export(repo, self.base_sha, self.base)
        self.diffs = [d for d in gitops.diff(repo, self.base_sha, head_sha) if not any(ignored(d.path, g) for g in self.cfg.review.ignore)]
        self.added = {d.path: set(d.added) for d in self.diffs}
        self.visible = {d.path: d.visible for d in self.diffs}
        if not trial:
            learn.collect(pid, self.cfg, self.host, self.row.id, self.pr.number)
        with session() as s:
            self.learnings = list(s.scalars(select(Learning).where(Learning.project_id == pid).order_by(Learning.id)))

        self.template = style.template(pid)
        if self.template is None and self.cfg.style.from_code and self.cfg.checks.style != "off":
            self.template = style.learn(self.project, self.cfg, repo, self.base_sha)
        self.loose = style.loose(self.cfg, self.template)

        jobs.note(f"{len(self.diffs)} changed files between {self.base_sha[:10]} and {head_sha[:10]}.")

        self.step(1, "Running the checks")
        found = self.analyse()
        self.step(2, "Looking up dependencies and callers")
        deps, tool = extras.dependencies(self.diffs, self.base, self.head) if self.cfg.checks.dependencies else ([], {"name": "dependencies", "status": "off", "detail": ""})
        self.note_tool(tool, {"osv"})
        tickets = list(dict.fromkeys(TICKET.findall(f"{self.pr.title} {self.pr.head_ref} {self.pr.body}")))[:5]
        found += deps + extras.hygiene(self.pr, self.diffs, tickets, self.cfg, self.head)
        self.ran.add("pull-request")
        found = [f for f in merge(tidy(found)) if not self.silenced(f)]

        touched = kg.touched(self.diffs, self.base, self.head)
        impact = graph.impact(touched, set(self.added) | {d.old_path for d in self.diffs})
        garbled = {f["path"] for f in found if f["rule"] == "conflict-marker"}  # symbols there cannot be read
        impact = [i for i in impact if i["path"] not in garbled]
        self.data: dict = {"impact": impact, "reviewers": extras.reviewers(repo, self.base_sha, self.base, self.diffs, self.pr.author)}
        for i in impact:
            found.append(extras.finding("graph", "caller-not-updated", "static", "medium" if i["state"] == "modified" else "high",
                                        f"`{i['symbol']}` {'was removed' if i['state'] == 'removed' else 'has a new signature'}, and {i['count']} caller(s) outside this change still use the old one: {', '.join(i['callers'][:4])}.",
                                        i["path"], i["line"]))
        self.ran.add("graph")
        for f in found:
            f["fingerprint"] = self.fingerprint(f)

        self.step(3, "The model is reviewing the change")
        found += self.ai(graph, touched, impact, tickets, found)
        for n in self.notes:
            jobs.note(n, "warning")
        self.step(5, "Saving the result" if trial or self.cfg.features.silent else "Posting the result")
        if trial:
            return self.keep_trial(found, t0)
        with session() as s:
            last = s.scalar(select(Run).where(Run.pr_id == self.row.id, Run.status == "done", Run.id != self.run_id).order_by(Run.id.desc()).limit(1))
        fixed = self.store(found)
        self.data["silent"] = self.cfg.features.silent
        if self.cfg.features.since_last and last and not last.summary.get("silent"):
            self.data["since"] = {"sha": last.head_sha[:10], "run": last.id, "fixed": len(fixed), "new": [f"{p}:{n}" if p and n else p for p, n in self.new_at], "open": self.still_open}
        self.publish(fixed, t0)

    def step(self, n: int, text: str) -> None:
        jobs.checkpoint()
        jobs.progress(text, n, 6)
        jobs.note(text + ".")

    def analyse(self) -> list[dict]:
        (self.work / "in").mkdir()
        changed = {d.path: d.ranges for d in self.diffs if d.status not in ("deleted", "binary")}  # a change that only removes lines counts too
        c = self.cfg
        (self.work / "in" / "config.json").write_text(json.dumps({
            "changed": changed, "checks": c.checks.model_dump(), "build": c.build.model_dump(), "embedded": c.embedded.model_dump(), "firmware": c.firmware.model_dump(),
            "style": c.style.model_dump(), "learned": self.template.data if self.template else {},
            "custom": [x.model_dump() for x in c.custom]}))
        phases = ["static"]
        if c.build.command or c.build.test_command or c.build.leak_commands or c.embedded.enabled or c.custom:
            if self.pr.fork and not c.sandbox.run_fork_code:
                self.notes.append("This comes from a fork, so its code was not built or run.")
            else:
                phases.append("dynamic")
        out = []
        for phase in phases:
            jobs.checkpoint()
            jobs.progress({"static": "Running the static checks", "dynamic": "Building, testing and measuring"}[phase])
            try:
                r = sandbox.run_phase(phase, self.project.slug, self.run_id, self.work, c)
            except sandbox.SandboxError as e:
                self.notes.append(f"The {phase} checks did not finish: {e}")
                self.tools.append({"name": f"{phase} container", "status": "failed", "detail": str(e)})
                self.metrics["incomplete"] = True
                continue
            for t in r["tools"]:
                name = "valgrind" if t["name"].startswith("valgrind: ") else t["name"]
                self.note_tool(t, FEEDS.get(name, {name}))
            out += [clip(f) for f in r["findings"] if isinstance(f, dict)]
            old = self.metrics.get("outside_change", 0)
            self.metrics |= {k: v for k, v in r["metrics"].items() if k in ("max_complexity", "tests_passed", "leaks", "memory", "diff_coverage", "outside_change", "style")}
            self.metrics["outside_change"] = old + self.metrics.get("outside_change", 0)
        return out

    def note_tool(self, tool: dict, feeds: set[str]) -> None:
        self.tools.append(tool)
        if tool["status"] != "off":
            jobs.note(f"{tool['name']}: {tool['status']}" + (f", {tool['seconds']} s" if tool.get("seconds") else ""), "warning" if tool["status"] in ("failed", "timeout") else "info")
        ran_anyway = tool["name"] in ("build", "tests", "firmware build") or tool["name"].startswith("valgrind: ")
        if tool["status"] in ("ok", "skipped") or (tool["status"] == "failed" and ran_anyway):
            self.ran |= feeds  # a failing build or test is a result; a crashed tool is not
        elif tool["status"] in ("failed", "timeout"):
            self.unsure |= feeds
            self.notes.append(f"{tool['name']} did not finish: {str(tool.get('detail', '')).strip().splitlines()[-1][:200] if tool.get('detail') else 'no details'}")

    def silenced(self, f: dict) -> bool:
        if f["category"] in ("lint", "static", "style") and style.is_loose(self.loose, f):
            return True
        return any(x.rule == f"{f['tool']}/{f['rule']}" and (not x.path_glob or fnmatch(f["path"], x.path_glob)) for x in self.learnings if x.rule)

    def fingerprint(self, f: dict) -> str:
        """Stable while code moves: it uses the text of the line, not its number."""
        spot = ""
        if f["path"] and f["line"]:
            lines = (gitops.read_file(self.head, f["path"]) or "").split("\n")
            spot = lines[f["line"] - 1].strip() if f["line"] <= len(lines) else ""
        what = "" if spot else re.sub(r"[\d,.%+-]+", "#", f["message"])
        return hashlib.sha256("\0".join([f["tool"], f["rule"], f["path"], spot, what]).encode()).hexdigest()[:24]

    def ai(self, graph: kg.Graph, touched: list[kg.Touched], impact: list[dict], tickets: list[str], found: list[dict]) -> list[dict]:
        llm = LLM(self.project.id, self.cfg)
        self.ai_state: dict[int, bool] | None = None
        with session() as s:
            earlier = [dict(id=r.id, path=r.path, line=r.line, message=r.message) for r in s.scalars(
                select(FindingRow).where(FindingRow.pr_id == self.row.id, FindingRow.tool == "ai", FindingRow.status == "open"))]
        docs = []
        if tickets and self.cfg.knowledge.jira_url:
            jira = Atlassian(self.cfg.knowledge, self.secrets)
            for t in tickets:
                try:
                    d = jira.ticket(t)
                    if d:
                        docs.append((d.title, d.text, d.url))
                except Exception as e:
                    self.notes.append(f"Could not read {t} from Jira: {type(e).__name__}")
        names = {t.name for t in touched}
        pages: list[WikiPage] = wiki.search(self.project.id, f"{self.pr.title} {self.pr.body} {' '.join(names)} {' '.join(self.added)}", names, near=graph.neighbours(touched))
        library = Library(self.project.id, list(wiki.all_pages(self.project.id).values()), docs)
        self.metrics["context"] = {"touched_symbols": len(touched), "graph_nodes": len(graph.nodes), "wiki_pages": [p.slug for p in pages], "tickets": [t for t, *_ in docs], "rules_checked": 0}
        skipped = review.select_files(self.diffs, self.cfg.review.max_diff_lines)
        looked_up: set[str] = set()
        kit = review.tools(self.head, graph, self.project.id, looked_up)
        try:
            llm.check()
            rules = review.pick_rules(llm, library.rules, self.diffs, skipped)
            prompt = review.build_prompt(self.pr, self.diffs, skipped, touched, impact, graph, pages, rules, docs, self.learnings, found, earlier, self.cfg, self.metrics)
            got: review.Review = llm.run("review", prompts.system(self.cfg.prompts, "review", self.cfg.comments), prompt, review.Described if self.cfg.features.describe else review.Review, kit)
            good = [f for f in got.findings if f.path in self.added]
            jobs.note(f"The model proposed {len(got.findings)} findings.")
            if good and self.cfg.review.verify:
                self.step(4, "Double-checking the findings")
            kept = review.verify(llm, good, self.diffs, kit, library) if good and self.cfg.review.verify else good
        except LLMUnavailable as e:
            self.notes.append(f"No AI review in this run: {e}. The tool results below are complete.")
            self.metrics["ai"] = False
            return []
        for f in kept:
            if f.category == "style" and rank(f.severity) > rank("low"):
                f.severity = "low"  # a matter of style never fails the gate
        self.metrics |= {"ai": True, "ai_proposed": len(got.findings), "ai_kept": len(kept)}
        if skipped:
            self.notes.append(f"Not reviewed by the model because the change is too large: {', '.join(skipped[:8])}{' and more' if len(skipped) > 8 else ''}")
        self.data |= got.model_dump(include={"summary", "walkthrough", "risk", "risk_reason", "review_minutes", "requirements", "questions"})
        self.ai_state = {x.id: x.fixed for x in got.previous}
        self.described = got if isinstance(got, review.Described) else None
        self.metrics["context"] |= {"rules_checked": len(library.rules), "wiki_looked_up": sorted(looked_up - {p.slug for p in pages})}
        cited = {hit[0] for f in kept for n in f.sources if (hit := library.find(n))}
        checks = {hit[0]: (hit[1], c) for c in got.rules if (hit := library.find(c.id)) and hit[1].kind == "rule"}
        self.data["rules"] = [{"page": r.title, "url": r.url, "rule": r.text, "status": c.status, "note": c.note, "reported": key in cited} for key, (r, c) in checks.items()]
        # The model may demote minor tool noise. It may not wave away anything that can fail the gate.
        for t in got.tool_triage:
            if not 0 <= t.id < len(found):
                continue
            if t.example.strip() and not t.noise and found[t.id]["suggestion"] is None:
                found[t.id]["fix"] += code_block(t.example)
            if t.noise and rank(found[t.id]["severity"]) < rank("high") and found[t.id]["category"] not in ("security", "memory"):
                found[t.id]["severity"] = "info"
                found[t.id]["message"] += f" (Judged as noise: {t.reason})"
        out = []
        for f in kept:
            end = max(f.end_line, f.line)
            row = extras.finding("ai", f.category, "static" if f.category in ("bug", "api", "maintainability", "concurrency", "performance", "requirement") else f.category,
                                 f.severity, f"**{f.title}**\n\n{f.explanation}" + (f"\n\n{basis}" if (basis := library.basis(f.sources)) else ""), f.path, f.line)
            row |= {"end_line": end, "suggestion": f.replacement}
            if f.example.strip():
                row["fix"] = code_block(f.example)
            row["fingerprint"] = self.fingerprint(row)
            out.append(row)
        return out

    def keep_trial(self, found: list[dict], t0: float) -> None:
        verdict = "fail" if self.metrics.get("incomplete") or any(rank(f["severity"]) >= rank(self.cfg.gate.fail_on) for f in found) else "pass"
        self.metrics["seconds"] = round(time.time() - t0, 1)
        with session() as s:
            r = s.get(Run, self.run_id)
            r.status, r.verdict, r.base_sha, r.tools, r.metrics, r.finished_at = "trial", verdict, self.base_sha, self.tools, self.metrics, now()
            r.summary = {**self.data, "notes": self.notes, "trial": True, "findings": found}

    def store(self, found: list[dict]) -> list[FindingRow]:
        """Match with earlier runs. Returns the findings this version fixes."""
        fixed = []
        self.new_at: list[tuple[str, int]] = []  # not open at the last review
        self.still_open = 0
        with session() as s:
            rows = {r.fingerprint: r for r in s.scalars(select(FindingRow).where(FindingRow.pr_id == self.row.id).order_by(FindingRow.id))}
            now_open, repeat = set(), {}
            for f in found:
                n = repeat[f["fingerprint"]] = repeat.get(f["fingerprint"], 0) + 1
                fp = f["fingerprint"] if n == 1 else f"{f['fingerprint'][:20]}-{n}"
                now_open.add(fp)
                r = rows.get(fp)
                if r is None:
                    r = FindingRow(pr_id=self.row.id, project_id=self.project.id, fingerprint=fp, tool=f["tool"], rule=f["rule"], category=f["category"])
                    s.add(r)
                    self.new_at.append((f["path"], f["line"]))
                elif r.status == "fixed" or r.status == "silenced":  # it came back, or its rule counts again
                    self.new_at.append((f["path"], f["line"]))
                    r.status, r.closed_at, r.comment_id = "open", None, "" if r.status == "fixed" else r.comment_id
                elif r.status == "open":
                    self.still_open += 1
                r.run_id, r.severity, r.path, r.line, r.end_line = self.run_id, f["severity"], f["path"], f["line"], f["end_line"]
                r.message, r.fix, r.suggestion = f["message"], f.get("fix", ""), f.get("suggestion")
                f["fingerprint"] = fp
            for fp, r in rows.items():
                if r.status != "open" or fp in now_open:
                    continue
                gone = r.path and r.path not in self.added
                if r.tool == "ai":
                    done = gone or bool(self.ai_state and self.ai_state.get(r.id))
                else:
                    done = r.tool in self.ran - self.unsure
                if done and not gone and self.silenced({k: getattr(r, k) for k in ("tool", "rule", "category", "severity", "path")}):
                    r.status, r.closed_at = "silenced", now()  # nobody fixed it; its rule no longer counts
                elif done:
                    r.status, r.closed_at = "fixed", now()
                    fixed.append(r)
                else:
                    self.still_open += 1
        self.also = {f["fingerprint"]: f.get("also", []) for f in found}
        return fixed

    def publish(self, fixed: list[FindingRow], t0: float) -> None:
        with session() as s:
            rows = list(s.scalars(select(FindingRow).where(FindingRow.pr_id == self.row.id, FindingRow.status == "open")))
        items = [dict(id=r.id, tool=r.tool, rule=r.rule, category=r.category, severity=r.severity, path=r.path, line=r.line, end_line=r.end_line, message=r.message,
                      fix=r.fix, suggestion=r.suggestion, posted=bool(r.comment_id), also=self.also.get(r.fingerprint, [])) for r in rows]
        items.sort(key=lambda f: (-rank(f["severity"]), f["path"], f["line"]))
        cfg = self.cfg
        verdict = "fail" if self.metrics.get("incomplete") or any(rank(f["severity"]) >= rank(cfg.gate.fail_on) for f in items) else "pass"

        new = [f for f in items if not f["posted"] and rank(f["severity"]) >= rank(cfg.review.inline_from) and f["line"] in self.visible.get(f["path"], ())][: cfg.review.max_inline]
        comments = [self.inline(f) for f in new]
        ids = self.host.post_inline(self.pr, comments)
        for f, cid in zip(new, ids, strict=True):
            f["posted"] = bool(cid)
        with session() as s:
            for f, cid in zip(new, ids, strict=True):
                s.get(FindingRow, f["id"]).comment_id = cid
        for r in fixed:
            if r.comment_id:
                self.host.fixed(self.pr.number, r.comment_id, f"✅ Fixed in `{self.pr.head_sha[:10]}`.")

        self.describe()
        self.data |= {"notes": self.notes, "memory": self.metrics.get("memory"), "diff_coverage": self.metrics.get("diff_coverage")}
        body = render.summary(self.run_id, self.data, items, verdict, cfg, self.host.supports_suggestions, self.pr.head_sha)
        cid = self.host.comment(self.pr.number, body, self.row.summary_comment_id)
        self.metrics |= {"seconds": round(time.time() - t0, 1), "files": len(self.diffs), "lines_added": sum(len(d.added) for d in self.diffs),
                         "lines_removed": sum(d.removed for d in self.diffs), "inline_posted": sum(1 for i in ids if i), "fixed": len(fixed),
                         "open": {k: sum(f["severity"] == k for f in items) for k in ("critical", "high", "medium", "low", "info")}}
        with session() as s:
            s.get(PullRequest, self.row.id).summary_comment_id = cid
            r = s.get(Run, self.run_id)
            r.status, r.verdict, r.base_sha, r.head_sha = "done", verdict, self.base_sha, self.pr.head_sha
            r.summary, r.tools, r.metrics, r.finished_at = self.data, self.tools, self.metrics, now()
        if cfg.gate.enabled:
            n = sum(rank(f["severity"]) >= rank(cfg.gate.fail_on) for f in items)
            text = "No blocking findings" if verdict == "pass" else f"{n} blocking finding{'s' if n != 1 else ''}" if n else "Some checks did not finish"
            self.host.status(self.pr.head_sha, "success" if verdict == "pass" else "failure", text, f"{settings.public_url}/#/runs/{self.run_id}")

    def describe(self) -> None:
        """Write the description, and the title if the author's says nothing. The author's own text stays."""
        if not self.described or self.cfg.features.silent:
            return
        d, now_ = self.described, self.host.get_pr(self.pr.number)  # they may have edited it meanwhile
        title = now_.title if d.title_is_clear or now_.title != self.pr.title else render.title(d.pr_title, now_.title)
        body = render.with_description(now_.body, d.pr_description)
        if (title, body) == (now_.title, now_.body.replace("\r\n", "\n")):
            return
        try:
            self.host.describe(self.pr.number, title, body)
        except ProviderError as e:
            log.warning("run %s: could not describe the pull request: %s", self.run_id, e)
            self.notes.append("Could not write the pull request's description. Check that the token may edit pull requests.")

    def inline(self, f: dict) -> Inline:
        a, b = f["line"], f["end_line"]
        added = self.added[f["path"]]
        whole = all(n in added for n in range(a, b + 1))  # hosts only accept ranges inside the diff
        text = (gitops.read_file(self.head, f["path"]) or "").split("\n")
        b = b if whole else a
        return Inline(f["path"], a, b, render.inline(f | {"suggestion": f["suggestion"] if whole else None}, self.cfg.comments), f["suggestion"] if whole else None, text[a - 1:b], b in added)


# Which finding names each analyzer step can produce.
FEEDS = {
    "ruff": {"ruff", "ruff-format"}, "biome": {"biome", "biome-format"}, "secrets": {"detect-secrets"}, "complexity": {"lizard"},
    "clang-tidy (build)": {"clang-tidy"}, "build": {"build", "compiler"}, "tests": {"tests", "asan", "ubsan", "coverage"}, "firmware build": {"build", "compiler"},
}


def code_block(code: str) -> str:
    code = code.strip("\n")
    return "\n\n" + (code if "```" in code else f"```\n{code}\n```")


def ignored(path: str, pattern: str) -> bool:
    return fnmatch(path, pattern) or (pattern.startswith("**/") and fnmatch(path, pattern[3:]))


def clip(f: dict) -> dict:
    """The sandbox ran untrusted code, so take only the fields and sizes we expect."""
    s = lambda k, n: str(f.get(k) or "")[:n]  # noqa: E731
    line = max(int(f.get("line") or 0), 0)
    sug = f.get("suggestion")
    return {"tool": s("tool", 60), "rule": s("rule", 160), "category": s("category", 20), "severity": f["severity"] if rank(s("severity", 10)) or f.get("severity") == "info" else "low",
            "message": s("message", 3000), "path": s("path", 500), "line": line, "end_line": max(int(f.get("end_line") or 0), line), "fix": s("fix", 2000),
            "suggestion": str(sug)[:5000] if sug is not None else None}


def tidy(found: list[dict]) -> list[dict]:
    """Formatting: one finding per file says enough."""
    by: dict[str, list[dict]] = {}
    for f in found:
        if f["category"] == "style" and f["rule"] == "format":
            by.setdefault(f["path"], []).append(f)
    out = [f for f in found if not (f["category"] == "style" and f["rule"] == "format")]
    for group in by.values():
        first = dict(group[0])
        if len(group) > 1:
            first |= {"message": f"{len(group)} places in this file differ from the project's formatting. Run the formatter.", "suggestion": None, "end_line": first["line"]}
        out.append(first)
    return out


TOPICS = [r"leak", r"double.?free|freed again|use.?after.?free|dealloc", r"strcpy|unbounded|no length limit|insecureAPI", r"shell", r"sql", r"null", r"uninit", r"overflow|bounds", r"unused"]


def merge(found: list[dict]) -> list[dict]:
    """Several tools often report one defect on one line. Keep the most severe and name the others."""
    best: dict[tuple, dict] = {}
    for f in sorted(found, key=lambda f: (-rank(f["severity"]), f["suggestion"] is None, not f["fix"])):
        text = f"{f['rule']} {f['message']}".lower()
        topic = next((t for t in TOPICS if re.search(t, text, re.I)), None) if f["category"] != "style" else None  # a name with "leak" in it is not a leak
        key = (f["path"], f["line"], topic or f"{f['tool']}/{f['rule']}") if f["line"] else (f["path"], f["tool"], f["rule"], f["message"])
        if key not in best:
            best[key] = f
        else:
            keep = best[key]
            if f["tool"] != keep["tool"] and f["tool"] not in keep.setdefault("also", []):
                keep["also"].append(f["tool"])
            keep["fix"] = keep["fix"] or f["fix"]
    return list(best.values())

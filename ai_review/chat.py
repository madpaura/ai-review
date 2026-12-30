"""Conversation in pull request comments."""
from __future__ import annotations

import re
from dataclasses import asdict

from sqlalchemy import select

from . import gitops, learn, prompts, render, review
from .config import settings
from .db import FindingRow, Learning, PullRequest, now, session
from .jobs import enqueue
from .knowledge import graph as kg
from .knowledge import wiki
from .llm import LLM, LLMUnavailable
from .pipeline import open_project, repo_lock, upsert_pr
from .providers import Event, is_ours
from .schema import ProjectSettings
from .security import clean_markdown


def addressed(ev: Event, project_id: int, cfg: ProjectSettings) -> str | None:
    """The message meant for us, or None. A reply inside one of our threads needs no mention."""
    if is_ours(ev.text):
        return None
    if re.fullmatch(r"[@/]help[\s.!?]*", ev.text.strip(), re.I):
        return "help"
    word = re.compile(rf"(?<!\w){re.escape(cfg.review.trigger)}(?!\w)", re.I)
    if word.search(ev.text):
        return word.sub("", ev.text).strip() or "help"
    if ev.root_id and ev.root_id != ev.comment_id:
        with session() as s:
            mine = s.scalar(select(FindingRow.id).where(FindingRow.project_id == project_id, FindingRow.comment_id == ev.root_id))
        if mine:
            return ev.text.strip()
    return None


def allowed(ev: Event, cfg: ProjectSettings) -> bool:
    return ev.trusted or ev.author.lower() in (m.lower().lstrip("@") for m in cfg.review.maintainers)


def handle(project_id: int, event: dict) -> None:
    ev = Event(**event)
    project, cfg, _, host = open_project(project_id)
    text = addressed(ev, project_id, cfg)
    if text is None or not allowed(ev, cfg):
        return
    pr = host.get_pr(ev.number)
    row = upsert_pr(project_id, pr)
    with session() as s:
        finding = s.scalar(select(FindingRow).where(FindingRow.pr_id == row.id, FindingRow.comment_id == ev.root_id)) if ev.root_id else None
    if finding and learn.agrees(text) and sum(m.ours for m in host.thread(ev)) < 2:  # later on, "makes sense" may be about our last answer
        text = "agree"
    answer = command(text, ev, project_id, row, finding, cfg)
    if answer is None:
        answer = converse(text, ev, project_id, cfg, host, pr, finding)
    host.reply(ev, answer)


def command(text: str, ev: Event, project_id: int, row: PullRequest, finding: FindingRow | None, cfg: ProjectSettings) -> str | None:
    m = re.match(r"(review|help|pause|resume|dismiss|ignore rule|remember|agreed?)\b[:\s]*(.*)", text, re.I | re.S)
    if not m:
        return None
    verb, rest = m[1].lower(), m[2].strip(" ,.!\n")
    if verb.startswith("agree"):
        if not finding:
            return "Say that in the finding's thread, so I know which one you mean." if not rest else None
        if re.search(r"\?|\b(but|not|except|however|with)\b|n['\u2019]t\b", rest, re.I):
            return None  # more to talk about
        if finding.status == "dismissed":
            return "This one was dismissed, so I did not note it."
        if cfg.comments.learn:
            learn.agree(finding.id, ev.author, rest)
            return "Thanks, noted. I'll look for this in later reviews too."
        return "Thanks for confirming."
    if verb in ("review", "help", "pause", "resume") and len(rest) > 20:
        return None  # a sentence that happens to start with the word
    if verb == "help":
        return render.help_text(cfg.review.trigger, cfg.comments.learn)
    if verb == "review":
        enqueue(project_id, "review", f"pr-{ev.number}", {"number": ev.number, "forced": True})
        return "Reviewing the latest commit now. I will update the summary when it is done."
    with session() as s:
        if verb in ("pause", "resume"):
            s.get(PullRequest, row.id).paused = verb == "pause"
            return f"Automatic reviews are paused here. `{cfg.review.trigger} resume` turns them on again." if verb == "pause" else "Automatic reviews are on again."
        if verb == "remember":
            if not rest:
                return "Tell me what to remember after the word, for example `remember we return error codes, never abort`."
            s.add(Learning(project_id=project_id, text=rest[:2000], author=ev.author))
            return "I will keep that in mind for this project. You can edit it in the dashboard under Team preferences."
        if not finding:
            return f"Use `{verb}` as a reply inside the finding's thread, so I know which one you mean."
        f = s.get(FindingRow, finding.id)
        f.status, f.closed_at = "dismissed", now()
        learn.withdraw(s, f.id)
        if verb == "ignore rule" and f.tool != "ai":
            s.add(Learning(project_id=project_id, text=f"Do not report {f.tool}/{f.rule}. {rest}".strip()[:2000], rule=f"{f.tool}/{f.rule}", author=ev.author))
            done = f"I will not report `{f.tool}/{f.rule}` in this project any more."
        else:
            if rest:
                s.add(Learning(project_id=project_id, text=f"Dismissed as not a problem: {f.message[:300]} Reason: {rest}"[:2000], author=ev.author))
            done = "Dismissed." + (" I noted the reason for later reviews." if rest else "")
    return done + " The merge status updates with the next review" + f" (`{cfg.review.trigger} review` runs one now)."


def converse(text: str, ev: Event, project_id: int, cfg: ProjectSettings, host, pr, finding: FindingRow | None) -> str:
    work = settings.data_dir / "work" / f"chat-{project_id}-{ev.comment_id}"
    try:
        llm = LLM(project_id, cfg)
        llm.check()
        with repo_lock(project_id):
            repo, base, head = gitops.fetch(project_id, host, pr)
        gitops.export(repo, head, work)
        diffs = gitops.diff(repo, base, head)
        graph = kg.Graph(project_id)
        pages = wiki.search(project_id, f"{text} {finding.message if finding else pr.title}", limit=3)
        focus = [d for d in diffs if finding and d.path == finding.path] or diffs
        shown = "\n\n".join(f"=== {d.path} ({d.status}) ===\n{d.text}" for d in focus)[:80_000]
        talk = "\n\n".join(f"{'You' if m.ours else m.author}: {m.text}" for m in host.thread(ev))
        prompt = "\n\n".join(x for x in [
            f"<pull_request>\n#{pr.number} {pr.title}\n{pr.body[:4000]}\n</pull_request>",
            f"<finding path={finding.path!r} line={finding.line} severity={finding.severity!r} source={finding.tool!r}>\n{finding.message}\n{finding.fix}\n</finding>" if finding else "",
            f"<files_changed>\n{', '.join(d.path for d in diffs)[:4000]}\n</files_changed>",
            f"<diff>\n{shown}\n</diff>",
            "\n".join(review.page_text(p) for p in pages),
            f"<conversation>\n{talk[-20000:]}\n</conversation>",
            f"Reply to this comment from {ev.author}:\n{text[:8000]}"] if x)
        return clean_markdown(llm.run("chat", prompts.system(cfg.prompts, "chat", cfg.comments), prompt, tools=review.tools(work, graph, project_id), effort="medium"))
    except LLMUnavailable as e:
        return f"I cannot answer questions right now: {e}. Commands such as `{cfg.review.trigger} help` still work."
    finally:
        gitops.remove(work)


def event_payload(ev: Event) -> dict:
    return asdict(ev)

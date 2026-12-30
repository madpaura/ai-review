"""What the team agrees with becomes knowledge for later reviews."""
from __future__ import annotations

import logging
import re
from datetime import timedelta
from fnmatch import fnmatch

from sqlalchemy import delete, select

from .db import FindingRow, KeptRule, Learning, now, session
from .render import crisp
from .schema import ProjectSettings

log = logging.getLogger(__name__)
SHOWN = 40  # newest agreed comments given to the model

_YES = (r"(?:i\s+)?(?:totally\s+|fully\s+)?agreed?|(?:good|nice|great)\s+(?:catch|point|find)|valid(?:\s+point)?|makes\s+sense|(?:you(?:'|\u2019)?re|you\s+are)\s+right"
        r"|will\s+fix(?:\s+(?:it|this))?|\+1|:\+1:|:thumbsup:|\U0001F44D[\U0001F3FB-\U0001F3FF]?|\u2764\ufe0f?|\U0001F4AF")
_MORE = r"yes|yep|thanks|thank\s+you|fixed|done|fixing(?:\s+(?:it|this))?|" + _YES
AGREES = re.compile(rf"(?:(?:yes|yep|thanks)[\s,.!]+)?(?:{_YES})(?:[\s,.!]+(?:{_MORE}))*[\s.!]*", re.I)


def agrees(text: str) -> bool:
    """Only a reply that says nothing else. "Agreed, but ..." is a conversation."""
    return bool(AGREES.fullmatch(text.strip()))


def agree(finding_id: int, who: str, note: str = "") -> bool:
    """Keep one entry per finding, also after an administrator removed it."""
    with session() as s:
        f = s.get(FindingRow, finding_id)
        if not f or f.agreed_by or f.status == "dismissed":
            return False
        f.agreed_by = who[:120]
        what, _ = crisp(f.message, "", 400)
        s.add(Learning(project_id=f.project_id, kind="agreed", finding_id=f.id, author=who[:120],
                       text=f"[{f.category}] {what}" + (f" Note from the team: {note}" if note else "")[:1000]))
    return True


def withdraw(s, finding_id: int) -> None:
    """The finding was dismissed after all."""
    s.execute(delete(Learning).where(Learning.finding_id == finding_id, Learning.kind == "agreed"))


def silence(s, project_id: int, rule: str, text: str, who: str, path_glob: str = "") -> None:
    """Stop reporting a rule. What it still has open is closed too, or the next review would call it fixed."""
    s.add(Learning(project_id=project_id, text=text[:2000], rule=rule, path_glob=path_glob, author=who[:120]))
    tool, _, name = rule.partition("/")
    for f in s.scalars(select(FindingRow).where(FindingRow.project_id == project_id, FindingRow.tool == tool, FindingRow.rule == name, FindingRow.status == "open")):
        if not path_glob or fnmatch(f.path, path_glob):
            f.status, f.closed_at = "silenced", now()


NOISE_DAYS, NOISE_LEAST, NOISE_SHARE = 90, 5, 0.8


def noisy(project_id: int) -> list[dict]:
    """Rules people mostly dismiss, for an administrator to decide on. AI findings follow no fixed rule, so they are left out."""
    with session() as s:
        kept = {r: at for r, at in s.execute(select(KeptRule.rule, KeptRule.at).where(KeptRule.project_id == project_id))}
        off = set(s.scalars(select(Learning.rule).where(Learning.project_id == project_id, Learning.rule != "", Learning.path_glob == "")))
        rows = s.scalars(select(FindingRow).where(FindingRow.project_id == project_id, FindingRow.tool != "ai", FindingRow.status.in_(("fixed", "dismissed")),
                                                 FindingRow.closed_at >= now() - timedelta(days=NOISE_DAYS)).order_by(FindingRow.id)).all()
    by: dict[str, list[FindingRow]] = {}
    for f in rows:
        rule = f"{f.tool}/{f.rule}"
        if rule not in off and (rule not in kept or f.closed_at > kept[rule]):
            by.setdefault(rule, []).append(f)
    out = []
    for rule, fs in by.items():
        gone = [f for f in fs if f.status == "dismissed"]
        if len(gone) >= NOISE_LEAST and len(gone) >= NOISE_SHARE * len(fs):
            out.append({"rule": rule, "dismissed": len(gone), "decided": len(fs), "severity": gone[-1].severity, "example": crisp(gone[-1].message, "", 200)[0], "where": f"{gone[-1].path}:{gone[-1].line}" if gone[-1].path else ""})
    return sorted(out, key=lambda x: -x["dismissed"])


def collect(project_id: int, cfg: ProjectSettings, host, pr_id: int, number: int) -> int:
    """Read the likes on our comments. Hosts send no event for a like, so this runs with each review and when the pull request closes."""
    if not cfg.comments.learn:
        return 0
    with session() as s:
        todo = {c: i for i, c in s.execute(select(FindingRow.id, FindingRow.comment_id).where(
            FindingRow.project_id == project_id, FindingRow.pr_id == pr_id, FindingRow.comment_id != "", FindingRow.agreed_by == "", FindingRow.status != "dismissed"))}
    if not todo:
        return 0
    try:
        likes = host.likes(number, list(todo), {m.lower().lstrip("@") for m in cfg.review.maintainers})
    except Exception as e:  # a review must not fail because of likes
        log.warning("project %s: could not read likes on #%s: %s", project_id, number, e)
        return 0
    return sum(agree(todo[c], who[0]) for c, who in likes.items() if who and c in todo)

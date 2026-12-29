"""What the team agrees with becomes knowledge for later reviews."""
from __future__ import annotations

import logging
import re

from sqlalchemy import delete, select

from .db import FindingRow, Learning, session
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

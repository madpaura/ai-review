"""Which settings count for a project: the built-in values, then its group's, then its own.

Groups and projects store only what differs from the level above them, so a later change there reaches them.
"""
from __future__ import annotations

from .db import Group, Project, session
from .schema import ProjectSettings

# Tied to one repository and its logins, so a group cannot set them.
OWN_ONLY = {"api_url", "knowledge.confluence_url", "knowledge.confluence_spaces", "knowledge.jira_url", "knowledge.jira_jql", "features.group_settings"}


def flat(raw: dict) -> dict:
    """{"review": {"ai": True}, "custom": []} becomes {"review.ai": True, "custom": []}."""
    out = {}
    for k, v in raw.items():
        out |= {f"{k}.{n}": x for n, x in v.items()} if isinstance(v, dict) else {k: v}
    return out


def nest(values: dict) -> dict:
    out: dict = {}
    for k, v in values.items():
        sec, _, name = k.partition(".")
        if name:
            out.setdefault(sec, {})[name] = v
        else:
            out[k] = v
    return out


def defaults() -> dict:
    return flat(ProjectSettings().model_dump())


def differing(values: dict, above: dict) -> dict:
    return {k: v for k, v in values.items() if k not in above or above[k] != v}


def shared(group_id: int | None, own: dict) -> dict:
    """What the group sets for this project, as flat values. Empty if the project does not follow its group."""
    if not group_id or not flat(own).get("features.group_settings", True):
        return {}
    with session() as s:
        g = s.get(Group, group_id)
    return {k: v for k, v in flat(g.settings or {}).items() if k not in OWN_ONLY} if g else {}


def of(p: Project) -> ProjectSettings:
    own = p.settings or {}
    return ProjectSettings.model_validate(nest(shared(p.group_id, own) | flat(own)))


def keep(p: Project) -> dict:
    """The project's settings as they work now, for when it leaves its group."""
    return nest(differing(flat(of(p).model_dump()), defaults()))

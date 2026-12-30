"""The code style learned from a project's existing code. The analyzer does the reading, in a container of its own."""
from __future__ import annotations

import json
import logging
from collections import Counter
from fnmatch import fnmatch
from pathlib import Path

from . import gitops, jobs, sandbox
from .config import settings
from .db import Project, StyleTemplate, now, session
from .schema import ProjectSettings

log = logging.getLogger(__name__)
LANGS = {"c": "C", "cpp": "C++", "python": "Python", "javascript": "JavaScript and TypeScript"}


def template(project_id: int) -> StyleTemplate | None:
    with session() as s:
        return s.get(StyleTemplate, project_id)


def recent(repo: Path, sha: str) -> list[str]:
    """Files changed most often lately, so that the style comes from the team's own code and not from libraries it copied in once."""
    seen: Counter = Counter()
    for commit in gitops.git(["log", "-n", "600", "--no-merges", "--name-only", "--format=%x00", sha], repo).split("\0"):
        paths = [p for p in commit.split("\n") if p.strip()]
        if len(paths) <= 40:  # a commit with more is an import or a sweep
            seen.update(paths)
    return [p for p, _ in seen.most_common(3000)]


def learn(p: Project, cfg: ProjectSettings, repo: Path, sha: str) -> StyleTemplate:
    """Read the code at this commit and keep the result. A failure is kept too, so that reviews go on without a template."""
    jobs.progress("Learning the style of the existing code")
    jobs.note("Reading the existing code for its style.")
    work, tag = settings.data_dir / "work" / f"style-{p.id}-{jobs.current()}", jobs.current()
    data, error = {}, ""
    try:
        gitops.export(repo, sha, work / "head")
        (work / "base").mkdir()
        (work / "in").mkdir()
        (work / "in" / "config.json").write_text(json.dumps({"ignore": cfg.review.ignore, "recent": recent(repo, sha)}))
        got = sandbox.run_phase("learn", p.slug, tag, work, cfg)
        if not isinstance(got.get("style"), dict):
            raise sandbox.SandboxError("the container image is older than ai-review. Build it again.")
        data = got["style"]
        for lang, x in data["languages"].items():
            form = x.get("formatter") or {}
            jobs.note(f"{LANGS[lang]}: read {x['read']} of {x['files']} files. {len(x['values'])} conventions found" + (f", and {form['name']} settings that keep {form['fit'] * 100:.0f}% of the lines." if form else "."))
        if not data["languages"]:
            jobs.note("There is too little code to learn from.", "warning")
    except (sandbox.SandboxError, gitops.GitError, KeyError, TypeError, ValueError) as e:
        log.exception("learning the style of project %s failed", p.id)
        error = f"The style could not be learned: {e}"[:1000]
        jobs.note(error, "error")
    finally:
        sandbox.cleanup(work, cfg)
        gitops.remove(work)
    with session() as s:
        row = s.get(StyleTemplate, p.id) or StyleTemplate(project_id=p.id)
        if not error or not row.data:  # a failure does not cost what was learned before
            row.data, row.sha, row.at = data, sha, now()
        row.error = error
        s.add(row)
    return row


def loose(cfg: ProjectSettings, t: StyleTemplate | None) -> list[str]:
    """Lint rules that do not count here: those the team turned off, and small ones that the existing code does not follow."""
    learned = list(t.data.get("lint") or {}) if t and cfg.style.from_code and cfg.checks.style != "off" else []
    return cfg.style.lint_off + [r for r in learned if not any(fnmatch(r, k) for k in cfg.style.lint_keep)]


def is_loose(rules: list[str], f: dict) -> bool:
    name = f"{f['tool']}/{f['rule']}"
    return any(fnmatch(name, r) for r in rules)


WORDS = {"indent": "indentation", "line_length": "line length", "quotes": "quotes"}


def in_words(told: dict | None) -> str:
    """The style in force for the changed languages, for the model."""
    return "\n".join(f"{LANGS.get(lang, lang)}: " + ", ".join(f"{WORDS.get(k, k)} {v}{' spaces' if k == 'indent' and v != 'tab' else ''}" for k, v in x.items() if k != "formatter")
                     for lang, x in (told or {}).items() if any(k != "formatter" for k in x))

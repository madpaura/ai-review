"""Findings and summaries as pull request comments."""
from __future__ import annotations

import re

from .config import settings
from .knowledge.cite import link
from .schema import Comments, rank
from .security import clean_markdown as clean

ICON = {"critical": "🛑", "high": "🔴", "medium": "🟠", "low": "🟡", "info": "⚪"}


WIDTH = 110  # characters in one line of a comment
FENCE = re.compile(r"^(`{3,}|~{3,})[^\n]*\n.*?^\1[ \t]*$", re.S | re.M)
LINK = re.compile(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)")


def seen(text: str) -> int:
    """How long the text looks: link addresses and marks do not show."""
    return len(re.sub(r"[*`]", "", LINK.sub(r"\1", text)))


def sentences(text: str) -> list[str]:
    """Paragraphs become running text. A title without a full stop gets one."""
    out = []
    for p in re.split(r"\n\s*\n", text):
        p = " ".join(re.sub(r"^\*\*(.+)\*\*$", r"\1", p.strip()).split())
        if p:
            out += re.split(r"(?<=[.!?])(?<!e\.g\.)(?<!i\.e\.)\s+(?=[A-Z`\"\u201c(\[*_])", p if p[-1] in ".!?:`" else p + ".")
    return out


def cut(text: str, room: int) -> str:
    if seen(text) <= room:
        return text
    text = re.sub(r"[\s,;:(]+(e\.g\.|i\.e\.)?$", "", LINK.sub(r"\1", text)[:max(room, 20)].rsplit(" ", 1)[0])
    return text + ("`" if text.count("`") % 2 else "") + ("**" if text.count("**") % 2 else "") + "\u2026"


def crisp(message: str, fix: str, room: int) -> tuple[str, list[str]]:
    """The text cut to whole sentences that fit, and the code blocks. The defect comes first, then its fix, then the details."""
    code = [m[0] for t in (message, fix) for m in FENCE.finditer(t)]
    say, todo = sentences(FENCE.sub("\n\n", message)), sentences(FENCE.sub("\n\n", fix))
    say = [x for x in say if x not in (".", ":")] or [""]
    if not room:
        return " ".join(say + todo), code
    kept = {0: cut(say[0], room)}
    room -= seen(kept[0])
    for n in ([len(say)] if todo else []) + [*range(1, len(say)), *range(len(say) + 1, len(say) + len(todo))]:
        x = (say + todo)[n]
        if seen(x) + 1 > room:
            if n in (1, len(say)) and room > 60:  # half a sentence of reason beats none
                kept[n], room = cut(x, room - 2), 0
            if n != len(say):
                break
            continue
        kept[n] = x
        room -= seen(x) + 1
    return " ".join(kept[n] for n in sorted(kept)), code


def inline(f: dict, how: Comments) -> str:
    """One paragraph a developer reads at a glance, then the code. The dashboard keeps the full text."""
    message, _, basis = f["message"].partition("\n\n**Based on:** ")
    links = list(dict.fromkeys(m[0] for m in LINK.finditer(basis)))[:2]
    tail = "" if f["tool"] == "ai" and not links else f" ({', '.join(links) if links else f['tool']})"
    head = f"{ICON[f['severity']]} **{f['severity'].capitalize()}:** "
    text, code = crisp(message, f.get("fix") or "", how.lines * WIDTH - seen(head + tail) if how.lines else 0)
    if not how.code or f.get("suggestion") is not None:  # the suggestion already shows the fix
        code = []
    text = text[:1].upper() + text[1:]
    if text.endswith(":"):  # it led to the code
        text, tail = text[:-1], tail + (":" if code else ".")
    return "\n\n".join([clean(head + text + tail), *(clean(c) for c in code)])


OURS = "*Description by ai-review. Text below this line is rewritten on each review.*"


def own_words(body: str) -> str:
    """What the author wrote, without our description."""
    body = body.replace("\r\n", "\n")
    head, found, _ = body.partition(OURS)
    return re.sub(r"\s*-{3}\s*$", "", head).rstrip() if found else body


def with_description(body: str, text: str) -> str:
    own = own_words(body).rstrip()
    return (f"{own}\n\n---\n" if own else "") + f"{OURS}\n\n{clean(text).strip()[:4000]}"


def title(new: str, old: str) -> str:
    """One line, with the ticket keys of the old title."""
    new = " ".join(clean(new).split()).rstrip(".")[:120]
    keys = [k for k in dict.fromkeys(re.findall(r"\b[A-Z][A-Z0-9]+-\d+\b", old)) if k not in new]
    return " ".join([*keys, new]) if new else old


def since(d: dict) -> str:
    places = ", ".join(f"`{x}`" for x in d["new"][:3] if x)
    more = len(d["new"]) - 3
    return (f"**Since the last review** (`{d['sha']}`): {d['fixed']} fixed, {len(d['new'])} new, {d['open']} still open."
            + (f" New: {places}{f' and {more} more' if more > 0 else ''}." if places else ""))


def size(n: int) -> str:
    return f"{n / 1024:.1f} KB" if abs(n) >= 1024 else f"{n} B"


def memory(m: dict) -> str:
    rows = ["| Region | Used | Size | Fill | This change |", "|---|---:|---:|---:|---:|"]
    for r in m["regions"]:
        delta = "no base build" if r["delta"] is None else ("+" if r["delta"] > 0 else "") + size(r["delta"]) if r["delta"] else "0"
        rows.append(f"| {r['name']} | {size(r['used'])} | {size(r['size'])} | {r['pct']}% | {delta} |")
    out = "\n".join(rows)
    if st := m.get("stack"):
        out += f"\n\nWorst-case stack: **{size(st['worst'])}**" + (f" of {size(st['size'])} reserved" if st["size"] else "") + f", through `{' → '.join(st['path'][:8])}`."
        if st.get("uncounted"):
            out += f" Not counted, because their stack use is unknown: {', '.join(f'`{x}`' for x in st['uncounted'])}."
        if st.get("unbounded"):
            out += f" No static limit for: {', '.join(f'`{x}`' for x in st['unbounded'])}."
    if m.get("moves"):
        basis = "measured cycles" if m.get("profiled") else "names and interrupt call paths, so confirm with a profile"
        out += f"\n\nPlacement plan, based on {basis}:\n\n| Symbol | Size | From | To | Why |\n|---|---:|---|---|---|\n"
        out += "\n".join(f"| `{x['symbol']}` | {size(x['size'])} | {x['from']} | {x['to']} | {x['why']} |" for x in m["moves"][:10])
    return out


def fold(title: str, body: str, html: bool) -> str:
    return f"<details><summary>{title}</summary>\n\n{body}\n\n</details>" if html else f"### {title}\n\n{body}"


def summary(run_id: int, data: dict, findings: list[dict], verdict: str, cfg, html: bool, sha: str) -> str:
    """`html` is False for Bitbucket, which does not render <details>."""
    show = cfg.comments
    line = lambda text, n=1: clean(crisp(text, "", n * WIDTH)[0])  # noqa: E731
    count = {s: sum(f["severity"] == s for f in findings) for s in ICON}
    total = ", ".join(f"{n} {s}" for s, n in count.items() if n) or "no findings"
    out = [f"## {'✅ Ready for human review' if verdict == 'pass' else '❌ Needs changes'}", f"Reviewed `{sha[:10]}`: {total}."]
    if data.get("since"):
        out.append(since(data["since"]))
    if data.get("notes"):
        out.append("\n".join(f"> ⚠️ {clean(n)}" for n in data["notes"]))
    if data.get("summary"):
        out.append(line(data["summary"], show.summary_lines))
        if show.risk:
            out.append(f"**Risk:** {data['risk']}, about {data['review_minutes']} min to review. {line(data['risk_reason'])}"
                       + (f" **Reviewers:** {', '.join(clean(r) for r in data['reviewers'])}" if data.get("reviewers") else ""))
    blockers = [f for f in findings if rank(f["severity"]) >= rank(cfg.gate.fail_on)]
    if blockers:
        out.append("### Fix before merging\n\n" + "\n".join(f"- {ICON[f['severity']]} {where(f)}{line(f['message'])}" for f in blockers[:15])
                   + (f"\n- and {len(blockers) - 15} more" if len(blockers) > 15 else ""))
    if show.requirements and data.get("requirements"):
        mark = {"partial": "🟠", "missing": "❌", "unclear": "❔"}
        todo = [r for r in data["requirements"] if r["status"] != "met"]
        out.append(f"### Requirements: {len(data['requirements']) - len(todo)} of {len(data['requirements'])} met"
                   + ("\n\n" + "\n".join(f"- {mark[r['status']]} {cell(r['item'])}: {line(r['note'])}" for r in todo) if todo else ""))
    if show.wiki_rules and (rules := [r for r in data.get("rules") or [] if r["status"] != "followed"]):
        mark = {"broken": "❌", "unclear": "❔"}
        out.append("### Wiki rules to look at\n\n| | Rule | Page | Note |\n|---|---|---|---|\n" + "\n".join(
            f"| {mark[r['status']]} | {cell(r['rule'])} | {cell(link(r['page'], r['url']))} | {cell(r['note'])} |" for r in sorted(rules, key=lambda r: r["status"])[:20]))
    if show.callers and data.get("impact"):
        out.append("### Callers this change does not update\n\n" + "\n".join(
            f"- `{i['symbol']}` {'was removed' if i['state'] == 'removed' else 'changed its signature'}: {', '.join(f'`{c}`' for c in i['callers'][:5])}" for i in data["impact"][:10]))
    if show.memory and data.get("memory"):
        out.append("### Memory fitment\n\n" + clean(memory(data["memory"])))
    if show.coverage and data.get("diff_coverage") is not None:
        out.append(f"**Coverage of changed lines:** {data['diff_coverage']}%")
    if show.questions and data.get("questions"):
        out.append("### Questions for the author\n\n" + "\n".join(f"- {clean(q)}" for q in data["questions"][:3]))
    if show.walkthrough and data.get("walkthrough"):
        out.append(fold("Walkthrough", "| File | Change |\n|---|---|\n" + "\n".join(f"| `{w['path']}` | {cell(w['change'])} |" for w in data["walkthrough"][:60]), html))
    rest = [f for f in findings if not f.get("posted") and f not in blockers]
    if rest and not show.more_findings:
        out.append(f"{len(rest)} more finding{'s are' if len(rest) > 1 else ' is'} in the report.")
    elif rest:
        out.append(fold(f"{len(rest)} more finding{'s' if len(rest) > 1 else ''} not posted inline",
                        "\n".join(f"- {ICON[f['severity']]} {where(f)}{line(f['message'])} ({f['tool']})" for f in rest[:40]), html))
    out.append(f"[Full report]({settings.public_url}/#/runs/{run_id}). Reply to any comment to discuss it, or write `@help` for all commands.")
    return "\n\n".join(out)[:60000]


def cell(text: str) -> str:
    return clean(text).replace("|", "\\|").replace("\n", " ")


def where(f: dict) -> str:
    return f"`{f['path']}:{f['line']}` " if f.get("path") and f.get("line") else f"`{f['path']}` " if f.get("path") else ""


def help_text(t: str, learns: bool = True) -> str:
    agree = f"\n- `agree` tells me the comment was useful{', and I look for the same problem in later reviews. A like does the same on GitHub and Bitbucket Data Center' if learns else ''}"
    return f"""**In a finding's thread**, just reply. No need to mention me.

- Any question gets an answer{agree}
- `dismiss <reason>` closes the finding, and I remember the reason
- `ignore rule <reason>` stops that rule for this project

**Anywhere in the pull request**

- `{t} <question>` asks me anything about the change
- `{t} review` reviews the latest commit now
- `{t} remember <preference>` teaches me something for later reviews
- `{t} pause` and `{t} resume` turn automatic reviews of this pull request off and on
- `@help` shows this list

{' '.join(f'{ICON[s]} {s}' for s in ICON)}"""
